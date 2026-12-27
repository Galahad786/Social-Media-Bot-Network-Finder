#ifndef COMMON_HPP
#define COMMON_HPP

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

struct CSRGraph {
    int n = 0;
    int64_t m = 0;
    std::vector<int64_t> row_ptr;  // size n + 1
    std::vector<int> col_idx;      // size 2 * m, each neighbor list sorted ascending
};

// Fast buffered ASCII integer reader for large edge-list files.
class FastIntReader {
public:
    explicit FastIntReader(const std::string& path) {
        fp_ = std::fopen(path.c_str(), "rb");
        if (!fp_) {
            throw std::runtime_error("Cannot open file: " + path);
        }
        buf_.resize(1 << 20);
    }

    ~FastIntReader() {
        if (fp_) std::fclose(fp_);
    }

    FastIntReader(const FastIntReader&) = delete;
    FastIntReader& operator=(const FastIntReader&) = delete;

    template <typename T>
    bool read_int(T& out) {
        int c = next_char();
        while (c != EOF) {
            if (c == '#') {
                while (c != EOF && c != '\n') c = next_char();
                continue;
            }
            if (c > ' ') break;
            c = next_char();
        }
        if (c == EOF) return false;
        T val = 0;
        while (c >= '0' && c <= '9') {
            val = val * 10 + static_cast<T>(c - '0');
            c = next_char();
        }
        out = val;
        return true;
    }

private:
    int next_char() {
        if (pos_ >= len_) {
            len_ = std::fread(buf_.data(), 1, buf_.size(), fp_);
            pos_ = 0;
            if (len_ == 0) return EOF;
        }
        return static_cast<unsigned char>(buf_[pos_++]);
    }

    std::FILE* fp_ = nullptr;
    std::vector<char> buf_;
    size_t pos_ = 0;
    size_t len_ = 0;
};

inline CSRGraph load_graph_csr(const std::string& path) {
    FastIntReader reader(path);
    int n = 0;
    int64_t m = 0;
    if (!reader.read_int(n) || !reader.read_int(m)) {
        throw std::runtime_error("Invalid graph header in: " + path);
    }

    std::vector<int> eu;
    std::vector<int> ev;
    eu.reserve(static_cast<size_t>(m));
    ev.reserve(static_cast<size_t>(m));

    std::vector<int64_t> deg(static_cast<size_t>(n), 0);
    int u = 0, v = 0;
    while (reader.read_int(u) && reader.read_int(v)) {
        if (u == v || u < 0 || v < 0 || u >= n || v >= n) continue;
        if (u > v) std::swap(u, v);
        eu.push_back(u);
        ev.push_back(v);
        deg[static_cast<size_t>(u)]++;
        deg[static_cast<size_t>(v)]++;
    }

    CSRGraph g;
    g.n = n;
    g.m = static_cast<int64_t>(eu.size());
    g.row_ptr.assign(static_cast<size_t>(n) + 1, 0);
    for (int i = 0; i < n; ++i) {
        g.row_ptr[static_cast<size_t>(i) + 1] = g.row_ptr[static_cast<size_t>(i)] + deg[static_cast<size_t>(i)];
    }

    g.col_idx.resize(static_cast<size_t>(g.row_ptr[static_cast<size_t>(n)]));
    std::vector<int64_t> cur = g.row_ptr;
    for (size_t i = 0; i < eu.size(); ++i) {
        int a = eu[i];
        int b = ev[i];
        g.col_idx[static_cast<size_t>(cur[static_cast<size_t>(a)]++)] = b;
        g.col_idx[static_cast<size_t>(cur[static_cast<size_t>(b)]++)] = a;
    }

    // Sort each neighbor list ascending.
    for (int i = 0; i < n; ++i) {
        auto begin = g.col_idx.begin() + g.row_ptr[static_cast<size_t>(i)];
        auto end = g.col_idx.begin() + g.row_ptr[static_cast<size_t>(i) + 1];
        std::sort(begin, end);
    }

    return g;
}

// Sorted-list intersection count between neighbors of u and v.
inline int count_common_neighbors(const CSRGraph& g, int u, int v) {
    int64_t i = g.row_ptr[static_cast<size_t>(u)];
    int64_t i_end = g.row_ptr[static_cast<size_t>(u) + 1];
    int64_t j = g.row_ptr[static_cast<size_t>(v)];
    int64_t j_end = g.row_ptr[static_cast<size_t>(v) + 1];
    const int* cols = g.col_idx.data();

    int count = 0;
    while (i < i_end && j < j_end) {
        int a = cols[i];
        int b = cols[j];
        if (a == b) {
            ++count;
            ++i;
            ++j;
        } else if (a < b) {
            ++i;
        } else {
            ++j;
        }
    }
    return count;
}

// Exact threshold check using sorted-list intersection with early exit.
inline bool is_strong_edge(const CSRGraph& g, int u, int v, int k) {
    if (k <= 0) return true;
    int64_t i = g.row_ptr[static_cast<size_t>(u)];
    int64_t i_end = g.row_ptr[static_cast<size_t>(u) + 1];
    int64_t j = g.row_ptr[static_cast<size_t>(v)];
    int64_t j_end = g.row_ptr[static_cast<size_t>(v) + 1];

    if (i_end - i < k || j_end - j < k) return false;

    const int* cols = g.col_idx.data();
    int count = 0;
    while (i < i_end && j < j_end) {
        int a = cols[i];
        int b = cols[j];
        if (a == b) {
            ++count;
            if (count >= k) return true;
            ++i;
            ++j;
        } else if (a < b) {
            ++i;
            if (i_end - i < k - count) return false;
        } else {
            ++j;
            if (j_end - j < k - count) return false;
        }
    }
    return false;
}

// Write "account group" lines using buffered C I/O.
inline void write_results(const std::string& path, const std::vector<int>& labels) {
    std::FILE* fp = std::fopen(path.c_str(), "wb");
    if (!fp) {
        throw std::runtime_error("Cannot open output file: " + path);
    }
    std::vector<char> out_buf;
    out_buf.reserve(1 << 20);
    char line[64];
    for (size_t i = 0; i < labels.size(); ++i) {
        int len = std::snprintf(line, sizeof(line), "%zu %d\n", i, labels[i]);
        if (out_buf.size() + static_cast<size_t>(len) > out_buf.capacity()) {
            std::fwrite(out_buf.data(), 1, out_buf.size(), fp);
            out_buf.clear();
        }
        out_buf.insert(out_buf.end(), line, line + len);
    }
    if (!out_buf.empty()) {
        std::fwrite(out_buf.data(), 1, out_buf.size(), fp);
    }
    std::fclose(fp);
}

#endif  // COMMON_HPP
