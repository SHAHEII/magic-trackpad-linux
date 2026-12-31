// SPDX-License-Identifier: GPL-3.0-or-later
fn main() {
    std::process::exit(magic_trackpad::cli::main(std::env::args().skip(1).collect()));
}
