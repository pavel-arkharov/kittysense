// Built twice by tests/CMakeLists.txt: default (no KS_DEVICE_ID) and
// -DKS_DEVICE_ID="bed2". EXPECT_DEVICE is the id the build expects.
#include "check.h"
#include "device_id.h"

#ifndef EXPECT_DEVICE
#define EXPECT_DEVICE "bed1"
#endif

int main() {
    CHECK_STR(ks::kDeviceId, EXPECT_DEVICE);
    CHECK_STR(ks::kClientId, "kittysense-" EXPECT_DEVICE);
    CHECK_STR(ks::kTopicState, "kittysense/" EXPECT_DEVICE "/state");
    CHECK_STR(ks::kTopicAvail, "kittysense/" EXPECT_DEVICE "/availability");
    CHECK_STR(ks::kTopicLedSet, "kittysense/" EXPECT_DEVICE "/led/set");
    CHECK_STR(ks::kTopicLedState, "kittysense/" EXPECT_DEVICE "/led/state");
    CHECK_STR(ks::kTopicConfigSet, "kittysense/" EXPECT_DEVICE "/config/set");
    DONE();
}
