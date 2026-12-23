// SPDX-License-Identifier: MIT
#pragma once

#include <stdexcept>
#include <string>
#include <utility>

// KEYBPM_VERSION comes from CMake (PROJECT_VERSION in CMakeLists.txt) and is
// the only definition of the version. There is deliberately no fallback: a
// build that reaches this line without the macro should fail to compile rather
// than quietly report a stale version.
#ifndef KEYBPM_VERSION
#error "KEYBPM_VERSION is not defined; build through CMake so PROJECT_VERSION is injected."
#endif

namespace keybpm {

inline constexpr const char* kVersion = KEYBPM_VERSION;

// A failure with a stable machine code, so a caller can branch on the cause
// instead of matching error prose. what() is still the single unprefixed
// message main() prints as one "Error:" line, so the CLI contract is
// unchanged; the code is additive.
class AnalysisError : public std::runtime_error {
 public:
  AnalysisError(std::string code, std::string message)
      : std::runtime_error(message), code_(std::move(code)) {}

  const std::string& code() const noexcept { return code_; }

 private:
  std::string code_;
};

// Spawn the Python analysis bridge.
//
// Error channel: in --json mode the child reports failure as a one-line JSON
// object on stdout ({"ok":false,"error_code":...,"message":...}) and the prose
// on stderr. This reads that envelope and rethrows it as an AnalysisError whose
// message is the child's message, so the failure stays machine-readable end to
// end. Without --json, or when the child predates the envelope (an old script,
// a crash before it emits, a signal, a timeout), the runner falls back to
// collapsing whatever the child printed into one line.
//
// Child stdout is the payload on success; child stderr is forwarded to the
// parent stderr.
std::string run_analysis(const char* argv0, const std::string& audio_file,
                         bool json_output, bool verbose = false);

}  // namespace keybpm
