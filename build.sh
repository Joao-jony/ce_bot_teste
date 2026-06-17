#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# build.sh — Compila jony_core.cpp → jony_core.so
# Uso: chmod +x build.sh && ./build.sh
# ─────────────────────────────────────────────────────────────────

set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "→ Compilando jony_core.cpp..."

g++ \
  -O3 \
  -march=native \
  -ffast-math \
  -funroll-loops \
  -shared \
  -fPIC \
  -o "$DIR/jony_core.so" \
  "$DIR/jony_core.cpp"

echo "✓ jony_core.so compilado com sucesso"

# Teste rápido de sanidade via Python
python3 - <<EOF
import ctypes

lib = ctypes.CDLL("$DIR/jony_core.so")

lib.score_opportunity.argtypes = [ctypes.c_double]*6
lib.score_opportunity.restype  = ctypes.c_double

# Caso de teste: 100 TKN1 (peso 10%) → TKN3 (peso 40%), pools equilibradas
score = lib.score_opportunity(100.0, 1000.0, 1000.0, 10.0, 40.0, 0.0)
print(f"  score teste (espera > 0): {score:.6f}")
assert score > 0, "ERRO: score devia ser positivo"

lib.best_amount.argtypes = [ctypes.c_double]*8
lib.best_amount.restype  = ctypes.c_double
amount = lib.best_amount(200.0, 0.25, 90.0, 1000.0, 1000.0, 10.0, 40.0, 0.0)
print(f"  best_amount teste: {amount:.4f}")

print("✓ Testes de sanidade passaram")
EOF

echo ""
echo "Pronto. Coloca jony_core.so e jony_core.cpp na mesma pasta que jony_v5.py"
