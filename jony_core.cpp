/*
╔══════════════════════════════════════════════════════════════╗
║  JONY BOT — Core de Cálculo em C++                          ║
║  Compilar: g++ -O3 -march=native -ffast-math -shared        ║
║             -fPIC -o jony_core.so jony_core.cpp             ║
╚══════════════════════════════════════════════════════════════╝

  Exporta 3 funções puras para o Python via ctypes:
    - score_opportunity()  → cálculo CPMM + PnL ponderado
    - calc_trend()         → tendência de preço
    - best_amount()        → amount óptimo por golden-section search
*/

#include <cmath>
#include <cstring>
#include <algorithm>
#include <stdint.h>

// ─── Garante que os símbolos são visíveis no Python via ctypes ───
#ifdef _WIN32
  #define EXPORT __declspec(dllexport)
#else
  #define EXPORT __attribute__((visibility("default")))
#endif

extern "C" {

// ────────────────────────────────────────────────────────────────
// score_opportunity
//
//  Replica exacta da lógica Python, mas sem overhead do
//  interpretador. Retorna o score final (pnl_ponderado * 0.8
//  + trend * 0.2). Retorna 0.0 se inválido.
//
//  Parâmetros:
//    amount_in   – tokens que o bot vai entregar
//    r_in        – reserva do token_in no pool
//    r_out       – reserva do token_out no pool
//    w_in        – peso (%) do token_in  (ex: 20.0)
//    w_out       – peso (%) do token_out (ex: 40.0)
//    trend       – valor já calculado por calc_trend()
// ────────────────────────────────────────────────────────────────
EXPORT double score_opportunity(
    double amount_in,
    double r_in,
    double r_out,
    double w_in,
    double w_out,
    double trend
) {
    if (r_in <= 0.0 || r_out <= 0.0 || amount_in <= 0.0)
        return 0.0;

    // CPMM com taxa 0.3%
    const double fee_in    = amount_in * 9970.0;
    const double amount_out = (fee_in * r_out) / (r_in * 10000.0 + fee_in);

    if (amount_out <= 0.0)
        return 0.0;

    const double valor_entregue = amount_in  * (w_in  / 100.0);
    const double valor_recebido = amount_out * (w_out / 100.0);

    if (valor_entregue <= 0.0)
        return 0.0;

    const double pnl = (valor_recebido - valor_entregue) / valor_entregue;

    return pnl * 0.80 + trend * 0.20;
}


// ────────────────────────────────────────────────────────────────
// calc_trend
//
//  Recebe o histórico de preços como array C de doubles.
//  Retorna a direcção normalizada para o lado correcto.
//
//  Parâmetros:
//    prices      – array de doubles com o histórico
//    n           – tamanho do array
//    buying1     – 1 = a comprar token1, 0 = a comprar token0
// ────────────────────────────────────────────────────────────────
EXPORT double calc_trend(
    const double* prices,
    int           n,
    int           buying1
) {
    if (n < 2)
        return 0.0;

    const int mid = std::max(1, n / 2);

    // Média da primeira metade
    double old_sum = 0.0;
    for (int i = 0; i < mid; ++i)
        old_sum += prices[i];
    const double old_avg = old_sum / (double)mid;

    if (old_avg <= 0.0)
        return 0.0;

    // Média da segunda metade
    const int new_count = n - mid;
    double new_sum = 0.0;
    for (int i = mid; i < n; ++i)
        new_sum += prices[i];
    const double new_avg = new_sum / (double)new_count;

    const double direction = (new_avg - old_avg) / old_avg;

    return buying1 ? direction : -direction;
}


// ────────────────────────────────────────────────────────────────
// best_amount  (BÓNUS — não existe no Python original)
//
//  Encontra o amount_in óptimo que maximiza o score usando
//  Golden-Section Search em O(log n) — muito mais rápido
//  que testar múltiplos amounts no Python.
//
//  Parâmetros:
//    balance     – saldo disponível do token_in
//    fraction    – FRACTION do bot (ex: 0.25)
//    max_trade   – MAX_TRADE do bot (ex: 90.0)
//    r_in, r_out – reservas do pool
//    w_in, w_out – pesos dos tokens
//    trend       – já calculado por calc_trend()
//
//  Retorna o amount óptimo (entre MIN=1.0 e max_trade).
// ────────────────────────────────────────────────────────────────
EXPORT double best_amount(
    double balance,
    double fraction,
    double max_trade,
    double r_in,
    double r_out,
    double w_in,
    double w_out,
    double trend
) {
    const double lo = 1.0;
    const double hi = std::min(max_trade, balance * fraction);
    if (hi <= lo) return lo;

    // Golden-section search (maximização)
    const double phi = 0.6180339887498949;   // (√5 - 1) / 2
    double a = lo, b = hi;
    double c = b - phi * (b - a);
    double d = a + phi * (b - a);

    for (int iter = 0; iter < 60; ++iter) {
        if (b - a < 1e-6) break;
        double fc = score_opportunity(c, r_in, r_out, w_in, w_out, trend);
        double fd = score_opportunity(d, r_in, r_out, w_in, w_out, trend);
        if (fc < fd) {
            a = c;
        } else {
            b = d;
        }
        c = b - phi * (b - a);
        d = a + phi * (b - a);
    }
    return (a + b) / 2.0;
}


// ────────────────────────────────────────────────────────────────
// score_batch  (BÓNUS — processa N oportunidades de uma vez)
//
//  Evita N chamadas Python→C++. Preenche o array out_scores.
//
//  Estrutura de cada entrada (6 doubles consecutivos):
//    [amount_in, r_in, r_out, w_in, w_out, trend]
// ────────────────────────────────────────────────────────────────
EXPORT void score_batch(
    const double* entries,   // array de 6*n doubles
    double*       out_scores,// array de n doubles (saída)
    int           n
) {
    for (int i = 0; i < n; ++i) {
        const double* e = entries + i * 6;
        out_scores[i] = score_opportunity(e[0], e[1], e[2], e[3], e[4], e[5]);
    }
}

} // extern "C"