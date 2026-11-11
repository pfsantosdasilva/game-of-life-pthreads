#!/usr/bin/env bash
# run_tests.sh - Test runner for the Game of Life programs.
#
# For every tests/inputs/NAME.txt it runs the program and diffs stdout against
# tests/expected/NAME.txt. For every tests/bad/*.txt it checks that the program
# exits non-zero and prints a message on stderr. It also checks the missing-file
# and wrong-argument-count cases. Prints PASS/FAIL per case and a summary;
# exits non-zero if any case fails.
#
# The program under test is taken from $BIN (default ./life_seq), so the same
# script is reused for the Pthreads binary. If $THREADS is set (for example
# "1 2 3 4 8") only the tests/inputs cases run, once per listed value, passing
# that value as the thread-count argument; the error cases are skipped.

BIN="${BIN:-./life_seq}"
DIR="$(cd "$(dirname "$0")" && pwd)"
pass=0
fail=0

report() {
    if [ "$1" -eq 0 ]; then
        echo "PASS $2"
        pass=$((pass + 1))
    else
        echo "FAIL $2 ${3:+($3)}"
        fail=$((fail + 1))
    fi
}

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

if [ -n "${THREADS:-}" ]; then
    for t in $THREADS; do
        for in in "$DIR"/inputs/*.txt; do
            name="$(basename "$in" .txt)"
            "$BIN" "$in" "$t" >"$tmp" 2>/dev/null
            rc=$?
            if [ "$rc" -ne 0 ]; then
                report 1 "$name T=$t" "exit code $rc"
            elif diff "$tmp" "$DIR/expected/$name.txt" >/dev/null; then
                report 0 "$name T=$t"
            else
                report 1 "$name T=$t" "output differs"
            fi
        done
    done
    echo "----"
    echo "Passed: $pass  Failed: $fail"
    [ "$fail" -eq 0 ]
    exit $?
fi

for in in "$DIR"/inputs/*.txt; do
    name="$(basename "$in" .txt)"
    "$BIN" "$in" >"$tmp" 2>/dev/null
    rc=$?
    if [ "$rc" -ne 0 ]; then
        report 1 "$name" "exit code $rc"
    elif diff "$tmp" "$DIR/expected/$name.txt" >/dev/null; then
        report 0 "$name"
    else
        report 1 "$name" "output differs"
    fi
done

expect_error() {
    local name="$1"
    shift
    local err
    err="$("$@" 2>&1 >/dev/null)"
    local rc=$?
    if [ "$rc" -ne 0 ] && [ -n "$err" ]; then
        report 0 "$name"
    else
        report 1 "$name" "rc=$rc, stderr='${err}'"
    fi
}

for in in "$DIR"/bad/*.txt; do
    expect_error "bad/$(basename "$in" .txt)" "$BIN" "$in"
done
expect_error "bad/missing_file" "$BIN" "$DIR/does_not_exist.txt"
expect_error "bad/no_arguments" "$BIN"
expect_error "bad/too_many_arguments" "$BIN" "$DIR/inputs/block.txt" extra

echo "----"
echo "Passed: $pass  Failed: $fail"
[ "$fail" -eq 0 ]
