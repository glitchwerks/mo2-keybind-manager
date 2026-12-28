#pragma once

#include <optional>
#include <utility>

namespace PassiveCapture
{
    // The original callback owns the operation and its result. Observing
    // arguments or publishing evidence must never prevent that call, and
    // an exception from the original must still reach its original caller.
    template<class Prepare, class Invoke, class Publish>
    void ForwardObserved(Prepare&& prepare, Invoke&& invoke, Publish&& publish)
    {
        decltype(prepare()) observation;
        try {
            observation = prepare();
        } catch (...) {
        }
        invoke();
        if (observation) {
            try {
                publish(std::move(*observation));
            } catch (...) {
            }
        }
    }
}
