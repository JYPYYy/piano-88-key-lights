#include <assert.h>
#include <stdio.h>
#include "quality_network_lease.h"
int main(void)
{
    uint64_t deadline = 3000000;
    int failures[] = {-1, 0, 408, 429, 500, 502, 503, 504};
    unsigned i;
    for (i = 0; i < sizeof(failures) / sizeof(failures[0]); i++)
    {
        assert(quality_network_failure_deadline(deadline, 500000, failures[i]) == deadline);
        assert(quality_network_failure_deadline(deadline, 2999999, failures[i]) == deadline);
        assert(quality_network_failure_deadline(deadline, 3000000, failures[i]) == 0);
    }
    for (i = 1; i <= 6; i++)
    {
        deadline = quality_network_failure_deadline(deadline, i * 500000ULL, 503);
        assert(deadline == (i < 6 ? 3000000ULL : 0));
    }
    assert(quality_network_failure_deadline(3000000, 500000, 401) == 0);
    assert(quality_network_failure_deadline(3000000, 500000, 403) == 0);
    assert(quality_network_failure_deadline(3000000, 500000, 409) == 0);
    assert(quality_network_failure_deadline(3000000, 500000, 422) == 0);
    assert(quality_network_failure_deadline(0, 500000, 503) == 0);
    puts("transient recovery preserves original deadline; sustained outage and rejection revoke: PASS");
    return 0;
}
