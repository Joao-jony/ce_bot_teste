"""
╔══════════════════════════════════════════════════════════════╗
║         BOT DO JONY — Nº 33108                               ║
║         Estratégia: Weight-Aware Smart Arbitrage v5          ║
║                                                              ║
║  v5 — Core de cálculo em C++ via ctypes                      ║
║  → config lida de "jony" (CONFIG["jony"])                    ║
║  → score_opportunity, calc_trend e best_amount em C++        ║
║  → score_batch para processar todos os pools de uma vez      ║
║  → best_amount com Golden-Section Search (amount óptimo)     ║
╚══════════════════════════════════════════════════════════════╝
"""

import os
import ctypes
import random
import pathlib
from dotenv import load_dotenv

from common.botBase import BaseBot
from common.config import CONFIG

load_dotenv()

_CFG = CONFIG.get("jony", {})   # chave correcta no config.json

# ─────────────────────────────────────────────────────────────────
# Carregamento do módulo C++
# Compila automaticamente se a .so não existir ainda.
# ─────────────────────────────────────────────────────────────────
def _load_core() -> ctypes.CDLL | None:
    """
    Tenta carregar jony_core.so.
    Se não existir, tenta compilar a partir de jony_core.cpp.
    Retorna None se não for possível (bot continua em Python puro).
    """
    so_path  = pathlib.Path(__file__).parent / "jony_core.so"
    cpp_path = pathlib.Path(__file__).parent / "jony_core.cpp"

    # Compilar se necessário
    if not so_path.exists() and cpp_path.exists():
        import subprocess
        result = subprocess.run(
            [
                "g++", "-O3", "-march=native", "-ffast-math",
                "-shared", "-fPIC",
                "-o", str(so_path), str(cpp_path)
            ],
            capture_output=True, text=True
        )
        if result.returncode != 0:
            print(f"[jony] ⚠ compilação C++ falhou — modo Python puro\n{result.stderr}")
            return None

    if not so_path.exists():
        return None

    lib = ctypes.CDLL(str(so_path))

    # score_opportunity(amount_in, r_in, r_out, w_in, w_out, trend) → double
    lib.score_opportunity.argtypes = [ctypes.c_double] * 6
    lib.score_opportunity.restype  = ctypes.c_double

    # calc_trend(prices*, n, buying1) → double
    lib.calc_trend.argtypes = [
        ctypes.POINTER(ctypes.c_double),
        ctypes.c_int,
        ctypes.c_int,
    ]
    lib.calc_trend.restype = ctypes.c_double

    # best_amount(balance, fraction, max_trade, r_in, r_out, w_in, w_out, trend) → double
    lib.best_amount.argtypes = [ctypes.c_double] * 8
    lib.best_amount.restype  = ctypes.c_double

    # score_batch(entries*, out_scores*, n)
    lib.score_batch.argtypes = [
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.c_int,
    ]
    lib.score_batch.restype = None

    print("[jony] ✓ módulo C++ carregado — modo turbo activo")
    return lib


_CORE: ctypes.CDLL | None = _load_core()


# ─────────────────────────────────────────────────────────────────
# Helpers para chamar o C++ de forma segura
# ─────────────────────────────────────────────────────────────────
def _c_score(amount_in, r_in, r_out, w_in, w_out, trend) -> float:
    if _CORE:
        return _CORE.score_opportunity(amount_in, r_in, r_out, w_in, w_out, trend)
    # Fallback Python
    fee_in     = amount_in * 9970
    amount_out = (fee_in * r_out) / (r_in * 10000 + fee_in)
    if amount_out <= 0:
        return 0.0
    val_in  = amount_in  * (w_in  / 100.0)
    val_out = amount_out * (w_out / 100.0)
    if val_in <= 0:
        return 0.0
    return ((val_out - val_in) / val_in) * 0.80 + trend * 0.20


def _c_trend(prices: list, buying1: bool) -> float:
    if _CORE and prices:
        arr = (ctypes.c_double * len(prices))(*prices)
        return _CORE.calc_trend(arr, len(prices), int(buying1))
    # Fallback Python
    if len(prices) < 2:
        return 0.0
    mid     = max(1, len(prices) // 2)
    old_avg = sum(prices[:mid]) / mid
    new_avg = sum(prices[mid:]) / len(prices[mid:])
    if old_avg <= 0:
        return 0.0
    d = (new_avg - old_avg) / old_avg
    return d if buying1 else -d


def _c_best_amount(balance, fraction, max_trade, r_in, r_out, w_in, w_out, trend) -> float:
    if _CORE:
        return _CORE.best_amount(balance, fraction, max_trade, r_in, r_out, w_in, w_out, trend)
    # Fallback Python — mantém comportamento original
    amount = min(max_trade, balance * fraction)
    return round(amount * random.uniform(0.85, 1.10), 4)


# ─────────────────────────────────────────────────────────────────
class JonyBot(BaseBot):

    def __init__(self, private_key: str, name: str):
        super().__init__(
            private_key=private_key,
            name=name,
            interval_key="jony"   # intervalo correcto no config.json
        )

        self.MIN_PROFIT  = _CFG.get("min_profit",     0.002)
        self.FRACTION    = _CFG.get("trade_fraction",  0.25)
        self.MAX_TRADE   = _CFG.get("max_trade",       90.0)
        self.MIN_BALANCE = _CFG.get("min_balance",     1.0)
        self.MAX_POOLS   = _CFG.get("max_pools_cycle", 3)

        self.weights       = {}
        self.price_history = {}
        self.HISTORY_SIZE  = 3

    # ─────────────────────────────────────────────────────────────
    def step(self):
        # 1. Pesos actuais
        try:
            self.weights = self.client.get_grading_weights()
            top = max(self.weights, key=self.weights.get) if self.weights else "?"
            self.log(f"pesos: {self.weights} | token mais valioso: {top}")
        except Exception as e:
            self.log(f"erro ao buscar pesos: {e}")
            self.weights = {}

        # 2. Pools
        pools = self.pools()
        if not pools:
            self.log("sem pools")
            return

        # 3. Histórico
        self._update_history(pools)

        # 4. Avaliar todas as oportunidades (batch C++ quando possível)
        opportunities = self._analyse_all(pools)

        if not opportunities:
            self.log("sem oportunidade rentável neste ciclo")
            return

        # 5. Executar as melhores
        opportunities.sort(key=lambda x: x["score"], reverse=True)
        executed = 0
        for opp in opportunities[:self.MAX_POOLS]:
            if self._execute(opp):
                executed += 1

        if executed == 0:
            self.log("oportunidades avaliadas mas nenhuma executada")

    # ─────────────────────────────────────────────────────────────
    def _analyse_all(self, pools):
        """
        Versão batch: calcula trend para cada par e chama
        score_batch do C++ de uma só vez para todos os candidatos.
        """
        candidates = []

        for pool in pools:
            token0 = pool["token0"]
            token1 = pool["token1"]
            sym0   = pool["symbol0"]
            sym1   = pool["symbol1"]
            r0     = pool["reserve0"]
            r1     = pool["reserve1"]
            pid    = pool["pool_id"].hex() if hasattr(pool["pool_id"], "hex") else str(pool["pool_id"])

            if r0 <= 0 or r1 <= 0:
                continue

            w0 = self.weights.get(sym0, 20.0)
            w1 = self.weights.get(sym1, 20.0)
            hist = self.price_history.get(pid, [])

            for token_in, token_out, sym_in, sym_out, w_in, w_out, r_in, r_out, buying1 in [
                (token0, token1, sym0, sym1, w0, w1, r0, r1, True),
                (token1, token0, sym1, sym0, w1, w0, r1, r0, False),
            ]:
                bal = self.balance(token_in)
                if bal < self.MIN_BALANCE:
                    continue

                # Calcular trend uma única vez e reutilizar
                trend = _c_trend(hist, buying1)

                # Amount óptimo via Golden-Section Search em C++
                amount = _c_best_amount(
                    bal, self.FRACTION, self.MAX_TRADE,
                    r_in, r_out, w_in, w_out,
                    trend
                )
                if amount < self.MIN_BALANCE:
                    continue

                candidates.append({
                    "token_in":  token_in,
                    "token_out": token_out,
                    "sym_in":    sym_in,
                    "sym_out":   sym_out,
                    "w_in":      w_in,
                    "w_out":     w_out,
                    "r_in":      r_in,
                    "r_out":     r_out,
                    "amount":    amount,
                    "trend":     trend,
                    "pair":      pool["pair"],
                })

        if not candidates:
            return []

        # 2ª passagem — score_batch em C++ (1 chamada para todos)
        if _CORE and candidates:
            n = len(candidates)
            DoubleArr = ctypes.c_double * (n * 6)
            entries   = DoubleArr()
            for i, c in enumerate(candidates):
                entries[i*6+0] = c["amount"]
                entries[i*6+1] = c["r_in"]
                entries[i*6+2] = c["r_out"]
                entries[i*6+3] = c["w_in"]
                entries[i*6+4] = c["w_out"]
                entries[i*6+5] = c["trend"]
            scores = (ctypes.c_double * n)()
            _CORE.score_batch(entries, scores, n)
            for i, c in enumerate(candidates):
                c["score"] = scores[i]
        else:
            for c in candidates:
                c["score"] = _c_score(
                    c["amount"], c["r_in"], c["r_out"],
                    c["w_in"],   c["w_out"], c["trend"]
                )

        return [c for c in candidates if c["score"] > self.MIN_PROFIT]

    # ─────────────────────────────────────────────────────────────
    def _execute(self, opp):
        try:
            self.swap(opp["token_in"], opp["token_out"], opp["amount"])
            self.log(
                f"✓ {opp['pair']} | "
                f"{opp['amount']:.2f} {opp['sym_in']}(w={opp['w_in']:.0f}%) "
                f"→ {opp['sym_out']}(w={opp['w_out']:.0f}%) | "
                f"score={opp['score']:.4f}"
            )
            return True
        except Exception as e:
            self.log(f"✗ swap falhou ({opp['pair']}): {e}")
            return False

    # ─────────────────────────────────────────────────────────────
    def _update_history(self, pools):
        for pool in pools:
            pid   = pool["pool_id"].hex() if hasattr(pool["pool_id"], "hex") else str(pool["pool_id"])
            price = pool.get("price01", 0)
            if pid not in self.price_history:
                self.price_history[pid] = []
            self.price_history[pid].append(price)
            if len(self.price_history[pid]) > self.HISTORY_SIZE:
                self.price_history[pid].pop(0)


# ─────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    JonyBot(
        private_key=os.getenv("BOT_Joao_pina_33108"),
        name="Jony (33108)"
    ).run()