#include "common.hpp"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <mpi.h>
#include <string>
#include <utility>
#include <vector>

int main(int argc, char** argv) {
    MPI_Init(&argc, &argv);

    int rank = 0;
    int size = 1;
    MPI_Comm_rank(MPI_COMM_WORLD, &rank);
    MPI_Comm_size(MPI_COMM_WORLD, &size);

    if (argc != 4) {
        if (rank == 0) {
            std::fprintf(stderr, "Usage: %s <graph> <k> <output>\n", argv[0]);
        }
        MPI_Finalize();
        return 1;
    }

    const std::string graph_path = argv[1];
    const int k = std::atoi(argv[2]);
    const std::string out_path = argv[3];

    // Rank 0 reads the graph from disk (excluded from timing).
    CSRGraph g;
    int n = 0;
    long long m = 0;
    long long num_adj = 0;

    if (rank == 0) {
        g = load_graph_csr(graph_path);
        n = g.n;
        m = static_cast<long long>(g.m);
        num_adj = static_cast<long long>(g.col_idx.size());
    }

    MPI_Barrier(MPI_COMM_WORLD);
    const double t_bcast_start = MPI_Wtime();

    // Broadcast sizes, then CSR arrays to all ranks.
    MPI_Bcast(&n, 1, MPI_INT, 0, MPI_COMM_WORLD);
    MPI_Bcast(&m, 1, MPI_LONG_LONG, 0, MPI_COMM_WORLD);
    MPI_Bcast(&num_adj, 1, MPI_LONG_LONG, 0, MPI_COMM_WORLD);

    if (rank != 0) {
        g.n = n;
        g.m = static_cast<int64_t>(m);
        g.row_ptr.resize(static_cast<size_t>(n) + 1);
        g.col_idx.resize(static_cast<size_t>(num_adj));
    }

    MPI_Bcast(g.row_ptr.data(), n + 1, MPI_LONG_LONG, 0, MPI_COMM_WORLD);
    // Broadcast col_idx in chunks if larger than INT_MAX (safe for huge graphs).
    const long long chunk = 1LL << 28;
    for (long long off = 0; off < num_adj; off += chunk) {
        int cnt = static_cast<int>(std::min(chunk, num_adj - off));
        MPI_Bcast(g.col_idx.data() + off, cnt, MPI_INT, 0, MPI_COMM_WORLD);
    }

    const double t_bcast_end = MPI_Wtime();

    // Equal contiguous block of accounts for this rank.
    const int base = n / size;
    const int rem = n % size;
    const int u_start = rank * base + std::min(rank, rem);
    const int u_end = u_start + base + (rank < rem ? 1 : 0);

    // ---- Step 1: Each rank tests edges u < v with u in [u_start, u_end) ----
    MPI_Barrier(MPI_COMM_WORLD);
    const double t1_start = MPI_Wtime();

    std::vector<std::pair<int, int>> local_strong;
    for (int u = u_start; u < u_end; ++u) {
        int64_t start = g.row_ptr[static_cast<size_t>(u)];
        int64_t end = g.row_ptr[static_cast<size_t>(u) + 1];
        for (int64_t idx = start; idx < end; ++idx) {
            int v = g.col_idx[static_cast<size_t>(idx)];
            if (v <= u) continue;
            if (is_strong_edge(g, u, v, k)) {
                local_strong.emplace_back(u, v);
            }
        }
    }

    MPI_Barrier(MPI_COMM_WORLD);
    const double t1_end = MPI_Wtime();

    long long local_count = static_cast<long long>(local_strong.size());
    long long total_strong = 0;
    MPI_Reduce(&local_count, &total_strong, 1, MPI_LONG_LONG, MPI_SUM, 0, MPI_COMM_WORLD);

    // ---- Step 2: Synchronous label propagation with MPI_Reduce(MPI_MIN) ----
    MPI_Barrier(MPI_COMM_WORLD);
    const double t2_start = MPI_Wtime();

    std::vector<int> label(static_cast<size_t>(n));
    for (int v = 0; v < n; ++v) {
        label[static_cast<size_t>(v)] = v;
    }
    std::vector<int> local_min(static_cast<size_t>(n));
    std::vector<int> global_min(rank == 0 ? static_cast<size_t>(n) : 0);

    int rounds = 0;
    while (true) {
        local_min = label;

        for (const auto& e : local_strong) {
            int u = e.first;
            int v = e.second;
            int lu = label[static_cast<size_t>(u)];
            int lv = label[static_cast<size_t>(v)];
            if (lv < local_min[static_cast<size_t>(u)]) {
                local_min[static_cast<size_t>(u)] = lv;
            }
            if (lu < local_min[static_cast<size_t>(v)]) {
                local_min[static_cast<size_t>(v)] = lu;
            }
        }

        MPI_Reduce(local_min.data(), rank == 0 ? global_min.data() : nullptr,
                   n, MPI_INT, MPI_MIN, 0, MPI_COMM_WORLD);

        int changed = 0;
        if (rank == 0) {
            for (int v = 0; v < n; ++v) {
                if (global_min[static_cast<size_t>(v)] != label[static_cast<size_t>(v)]) {
                    changed = 1;
                    break;
                }
            }
            label.swap(global_min);
        }

        MPI_Bcast(&changed, 1, MPI_INT, 0, MPI_COMM_WORLD);
        MPI_Bcast(label.data(), n, MPI_INT, 0, MPI_COMM_WORLD);

        rounds++;
        if (!changed) break;
    }

    MPI_Barrier(MPI_COMM_WORLD);
    const double t2_end = MPI_Wtime();

    if (rank == 0) {
        const double bcast_s = t_bcast_end - t_bcast_start;
        const double step1_s = t1_end - t1_start;
        const double step2_s = t2_end - t2_start;
        const double total_s = bcast_s + step1_s + step2_s;

        std::printf("Mode: MPI procs=%d k=%d N=%d M=%lld strong_edges=%lld\n",
                    size, k, n, m, total_strong);
        std::printf("Bcast:  %.6f s\n", bcast_s);
        std::printf("Step 1: %.6f s\n", step1_s);
        std::printf("Step 2: %.6f s\n", step2_s);
        std::printf("Total:  %.6f s\n", total_s);
        std::printf("Rounds: %d\n", rounds);

        // Rank 0 writes output (excluded from timing).
        write_results(out_path, label);
    }

    MPI_Finalize();
    return 0;
}
