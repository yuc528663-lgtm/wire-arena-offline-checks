#!/bin/sh
set -eu
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -f "$work/parser.o"; rmdir "$work"' EXIT
"${ZIG:-zig}" cc -target wasm32-freestanding -Oz -std=c11 -nostdlib -fno-builtin \
  -fno-delete-null-pointer-checks -c parser.c -o "$work/parser.o"
"${ZIG:-zig}" wasm-ld --no-entry --export-memory --global-base=262144 \
  -z stack-size=32768 --initial-memory=1048576 --strip-all -o submission.wasm "$work/parser.o"
