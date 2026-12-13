#pragma once
#include <cmath>
#include <cstdio>
#include <cstring>
static int g_fail = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); ++g_fail; } } while (0)
#define CHECK_NEAR(a, b, eps) CHECK(std::fabs((double)(a) - (double)(b)) <= (eps))
#define CHECK_STR(a, b) do { if (std::strcmp((a), (b)) != 0) { std::printf("FAIL %s:%d: '%s' != '%s'\n", __FILE__, __LINE__, (a), (b)); ++g_fail; } } while (0)
#define DONE() do { std::printf(g_fail ? "%d failure(s)\n" : "ok\n", g_fail); return g_fail ? 1 : 0; } while (0)
