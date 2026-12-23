// SPDX-License-Identifier: MIT
#pragma once

#include <string>

// KEYBPM_VERSION comes from CMake (PROJECT_VERSION in CMakeLists.txt) and is
// the only definition of the version. There is deliberately no fallback: a
// build that reaches this line without the macro should fail to compile rather
// than quietly report a stale version.
#ifndef KEYBPM_VERSION
#error "KEYBPM_VERSION is not defined; build through CMake so PROJECT_VERSION is injected."
#endif

namespace keybpm {

inline constexpr const char* kVersion = KEYBPM_VERSION;

// Spawn the Python analysis bridge. Child stdout is the payload; child stderr
// is forwarded to the parent stderr on success. Failures throw a single
// unprefixed message for main() to print as one "Error:" line.
std::string run_analysis(const char* argv0, const std::string& audio_file,
                         bool json_output, bool verbose = false);

}  // namespace keybpm
