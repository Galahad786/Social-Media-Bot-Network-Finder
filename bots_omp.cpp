#include "common.hpp"

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <omp.h>
#include <string>
#include <utility>
#include <vector>

int main(int argc, char** argv) {
    if (argc != 5) {
        std::fprintf(stderr, "Usage: %s <graph> <k> <threads> <output>\n", argv[0]);
        return 1;
    }

    const std::string graph_path = argv[1];
    const int k = std::atoi(argv[2]);
    const int threads = std::atoi(argv[3]);
    const std::string out_path = argv[4];

    if (threads < 1) {
        std::fprintf(stderr, "Error: threads must be >= 1\n");
        return 1;
    }

    // File loading (excluded from timing).
    CSRGraph g = load_graph_csr(graph_path);
    const int n = g.n;

    omp_set_num_threads(threads);

    // ---- Step 1: Identify strong edges (u < v with >= k common neighbors) ----
    const auto t1_start = std::chrono::steady_clock::now();

    std::vector<std::vector<std::pair<int, int>>> thread_edges;
    int actual_threads = 1;

    #pragma omp parallel
    {
        #pragma omp single
        {
            actual_threads = omp_get_num_threads();
            thread_edges.resize(static_cast<size_t>(actual_threads));
        }

        const int tid = omp_get_thread_num();
        auto& local = thread_edges[static_cast<size_t>(tid)];

        #pragma omp for schedule(dynamic, 64)
        for (int u = 0; u < n; ++u) {
            int64_t start = g.row_ptr[static_cast<size_t>(u)];
            int64_t end = g.row_ptr[static_cast<size_t>(u) + 1];
            for (int64_t idx = start; idx < end; ++idx) {
                int v = g.col_idx[static_cast<size_t>(idx)];
                if (v <= u) continue;
                if (is_strong_edge(g, u, v, k)) {
                    local.emplace_back(u, v);
                }
            }
        }
    }

    // Build symmetric CSR of the strong subgraph for fast read-only Step 2.
    std::vector<int64_t> s_deg(static_cast<size_t>(n), 0);
    int64_t strong_edge_count = 0;
    for (const auto& local : thread_edges) {
        strong_edge_count += static_cast<int64_t>(local.size());
        for (const auto& e : local) {
            s_deg[static_cast<size_t>(e.first)]++;
            s_deg[static_cast<size_t>(e.second)]++;
        }
    }

    std::vector<int64_t> s_row(static_cast<size_t>(n) + 1, 0);
    for (int i = 0; i < n; ++i) {
        s_row[static_cast<size_t>(i) + 1] = s_row[static_cast<size_t>(i)] + s_deg[static_cast<size_t>(i)];
    }
    std::vector<int> s_col(static_cast<size_t>(s_row[static_cast<size_t>(n)]));
    std::vector<int64_t> s_cur = s_row;
    for (const auto& local : thread_edges) {
        for (const auto& e : local) {
            s_col[static_cast<size_t>(s_cur[static_cast<size_t>(e.first)]++)] = e.second;
            s_col[static_cast<size_t>(s_cur[static_cast<size_t>(e.second)]++)] = e.first;
        }
    }

    const auto t1_end = std::chrono::steady_clock::now();

    // ---- Step 2: Label propagation (two arrays, min neighbor label) ----
    const auto t2_start = std::chrono::steady_clock::now();

    std::vector<int> label(static_cast<size_t>(n));
    std::vector<int> new_label(static_cast<size_t>(n));

    #pragma omp parallel for schedule(static)
    for (int v = 0; v < n; ++v) {
        label[static_cast<size_t>(v)] = v;
    }

    int rounds = 0;
    while (true) {
        int64_t changes = 0;

        #pragma omp parallel for schedule(static) reduction(+:changes)
        for (int v = 0; v < n; ++v) {
            int cur = label[static_cast<size_t>(v)];
            int best = cur;
            int64_t start = s_row[static_cast<size_t>(v)];
            int64_t end = s_row[static_cast<size_t>(v) + 1];
            for (int64_t idx = start; idx < end; ++idx) {
                int w = s_col[static_cast<size_t>(idx)];
                int lw = label[static_cast<size_t>(w)];
                if (lw < best) best = lw;
            }
            new_label[static_cast<size_t>(v)] = best;
            if (best != cur) {
                changes++;
            }
        }

        label.swap(new_label);
        rounds++;
        if (changes == 0) break;
    }

    const auto t2_end = std::chrono::steady_clock::now();

    const double step1_s = std::chrono::duration<double>(t1_end - t1_start).count();
    const double step2_s = std::chrono::duration<double>(t2_end - t2_start).count();
    const double total_s = step1_s + step2_s;

    std::printf("Mode: OpenMP threads=%d k=%d N=%d M=%lld strong_edges=%lld\n",
                actual_threads, k, n, static_cast<long long>(g.m),
                static_cast<long long>(strong_edge_count));
    std::printf("Step 1: %.6f s\n", step1_s);
    std::printf("Step 2: %.6f s\n", step2_s);
    std::printf("Total:  %.6f s\n", total_s);
    std::printf("Rounds: %d\n", rounds);

    // Output writing (excluded from timing).
    write_results(out_path, label);
    return 0;
}
