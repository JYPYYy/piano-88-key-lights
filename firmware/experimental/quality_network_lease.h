// Failed transport never renews a lease. Explicit rejection revokes it.
#ifndef PIANO_QUALITY_NETWORK_LEASE_H
#define PIANO_QUALITY_NETWORK_LEASE_H
#include <stdint.h>
static inline uint64_t quality_network_failure_deadline(uint64_t deadline, uint64_t now, int status)
{
    if (now >= deadline)
    {
        return 0;
    }
    if (status <= 0 || status == 408 || status == 429 || (status >= 500 && status <= 599))
    {
        return deadline;
    }
    return 0;
}
#endif
