// Native C++ body for the one Machine function without a CEL body.
// Written by hand against generated/machine_native.hpp; checked by the golden traces.
#include "machine_native.hpp"

namespace machine::native {

void outboxUpload(::hmi::Upload& out, const ::hmi::MachineData& d) {
    for (const auto& batch : d.outbox())
        for (const auto& set : batch.sets()) *out.add_results() = set;
}

}  // namespace machine::native
