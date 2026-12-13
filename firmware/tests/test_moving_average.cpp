#include "check.h"
#include "moving_average.h"
using ks::MovingAverage;
int main() {
    MovingAverage m(3);
    CHECK(m.empty());
    CHECK_NEAR(m.average(), 0, 1e-6);
    m.add(1); CHECK_NEAR(m.average(), 1, 1e-6);
    m.add(2); CHECK_NEAR(m.average(), 1.5, 1e-6);
    m.add(3); CHECK_NEAR(m.average(), 2, 1e-6);
    m.add(10); CHECK_NEAR(m.average(), 5, 1e-6);  // 2,3,10
    float out[32];
    size_t n = m.samples(out, 32);
    CHECK(n == 3); CHECK(out[0] == 2 && out[1] == 3 && out[2] == 10);
    n = m.samples(out, 2);  // newest two
    CHECK(n == 2); CHECK(out[0] == 3 && out[1] == 10);
    m.setWindow(5);  // changing N clears window
    CHECK(m.empty() && m.window() == 5);
    m.setWindow(0); CHECK(m.window() == 1);
    m.setWindow(100); CHECK(m.window() == 32);
    for (int i = 0; i < 100; ++i) m.add(static_cast<float>(i));
    CHECK(m.count() == 32);
    CHECK_NEAR(m.average(), (68 + 99) / 2.0, 1e-3);
    n = m.samples(out, 32);
    CHECK(out[0] == 68 && out[31] == 99);
    DONE();
}
