// Fixed-capacity moving average over the last N samples. Header-only, no
// hardware dependencies (host-testable).
#pragma once

#include <cstddef>

namespace ks {

class MovingAverage {
public:
    static constexpr size_t kMaxN = 32;

    explicit MovingAverage(size_t n = 5) { setWindow(n); }

    // Changing the window size clears the history (a new window starts).
    void setWindow(size_t n) {
        if (n < 1) n = 1;
        if (n > kMaxN) n = kMaxN;
        n_ = n;
        clear();
    }

    void clear() { count_ = 0; head_ = 0; }

    void add(float v) {
        buf_[head_] = v;
        head_ = (head_ + 1) % n_;
        if (count_ < n_) ++count_;
    }

    size_t window() const { return n_; }
    size_t count() const { return count_; }
    bool empty() const { return count_ == 0; }

    float average() const {
        if (count_ == 0) return 0.0f;
        double s = 0.0;
        for (size_t i = 0; i < count_; ++i) s += buf_[i];
        return static_cast<float>(s / static_cast<double>(count_));
    }

    // Copies samples oldest -> newest into out (up to cap); returns count.
    size_t samples(float* out, size_t cap) const {
        size_t k = count_ < cap ? count_ : cap;
        size_t start = (count_ < n_) ? 0 : head_;
        size_t skip = count_ - k;  // drop the oldest if cap is too small
        for (size_t i = 0; i < k; ++i) out[i] = buf_[(start + skip + i) % n_];
        return k;
    }

private:
    float buf_[kMaxN] = {};
    size_t n_ = 5;
    size_t count_ = 0;
    size_t head_ = 0;
};

}  // namespace ks
