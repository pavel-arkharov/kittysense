// An explicit MQTT_CLIENT_ID in secrets.h overrides the derived client id but
// not the topics.
#define KS_DEVICE_ID "bed2"
#define MQTT_CLIENT_ID "custom-client"
#include "check.h"
#include "device_id.h"

int main() {
    CHECK_STR(ks::kClientId, "custom-client");
    CHECK_STR(ks::kTopicState, "kittysense/bed2/state");
    CHECK_STR(ks::kTopicAvail, "kittysense/bed2/availability");
    DONE();
}
