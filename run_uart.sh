#!/bin/sh
set -eu
cd "$(dirname "$0")"
out=$(mktemp -d)
trap 'rm -f "$out/uart.vvp"; rmdir "$out"' EXIT
iverilog -g2012 -Wall -s tb -o "$out/uart.vvp" uart.sv
vvp "$out/uart.vvp" "$@"
