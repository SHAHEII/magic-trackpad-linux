// SPDX-License-Identifier: GPL-3.0-or-later
fn main() {
    // The tests find controls by name, which needs debug info in the interface.
    let debug = std::env::var("PROFILE").is_ok_and(|profile| profile == "debug");
    let config = slint_build::CompilerConfiguration::new().with_debug_info(debug);
    slint_build::compile_with_config("ui/main.slint", config).expect("the interface compiles");
}
