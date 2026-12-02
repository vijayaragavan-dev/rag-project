#!/usr/bin/env bash
# R2 evidence harness — Milestone 1 database foundation.
#
# Runs INSIDE a disposable pgvector/pgvector:pg17 container.
#   /repo  repository root, mounted read-only
#   /out   evidence log directory, mounted writable
#
# Phases:
#   01  clean apply: stubs + eight migrations, each in one transaction
#   02  regression suites (20/30/40 + the R1 test) — expect 100 ok
#   03  rerun probe on a clone — measures idempotence per file and rollback
#   04  failure injection into copies of two migrations — proves rollback
#   05  summary
#
# No network, no Supabase, no credential. Every database is disposable.

set -u
export LC_ALL=C

REPO=${REPO:-/repo}
OUT=${OUT:-/out}
WORK=${WORK:-/tmp/m1-r2}
MIG_DIR="$REPO/supabase/migrations"
SQL_DIR="$REPO/docs/test-evidence/m1-migration-apply/sql"
R1_TEST="$REPO/supabase/tests/r1_auth_uid_privilege.sql"
PSQL="psql -U postgres -X"

mkdir -p "$OUT" "$WORK/fail"
for f in 00-environment.log 01-clean-apply.log 02-suites.log 03-rerun-probe.log 04-failure-injection.log 05-summary.log; do
  : > "$OUT/$f"
done

RESULT=PASS

say() { printf '%s\n' "$*" | tee -a "$OUT/05-summary.log"; }
fail() { RESULT=FAIL; say "CHECK_FAILED: $*"; }

# psql helper: quiet, tuples-only, unaligned, database as first arg.
q() {
  db=$1
  shift
  psql -U postgres -X -q -At -d "$db" "$@"
}

reset_db() {
  psql -U postgres -X -q -d postgres -c "drop database if exists $1 with (force)" >/dev/null 2>&1
  psql -U postgres -X -q -d postgres -c "create database $1" >/dev/null 2>&1
}

snapshot() {
  # One line, pipe-separated, of the object classes a migration can change.
  # Extension-owned functions are excluded so the count reflects application
  # objects even when pgvector is installed in public on a stock cluster.
  psql -U postgres -X -q -At -F '|' -d "$1" -c "
    select
      (select count(*) from pg_tables where schemaname = 'public'),
      (select count(*) from pg_indexes where schemaname = 'public'),
      (select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'public'
          and not exists (select 1 from pg_depend d
            where d.classid = 'pg_proc'::regclass and d.objid = p.oid and d.deptype = 'e')),
      (select count(*) from pg_policies where schemaname = 'public'),
      (select count(*) from pg_trigger where not tgisinternal),
      (select count(*) from information_schema.role_table_grants
        where grantee in ('app_user', 'app_worker')),
      (select count(*) from pg_default_acl)"
}

# ---------------------------------------------------------------------------
# 00 — environment and input hashes
# ---------------------------------------------------------------------------
{
  echo "R2 migration evidence run"
  date -u +"utc=%Y-%m-%dT%H:%M:%SZ"
  echo "kernel=$(uname -srm)"
  psql --version
  q postgres -c "select version()"
  q postgres -c "show server_version_num"
  echo "--- input hashes (sha256) ---"
  sha256sum "$MIG_DIR"/*.sql "$R1_TEST" \
    "$SQL_DIR/00_stubs.sql" "$SQL_DIR/20_behaviour.sql" \
    "$SQL_DIR/30_structure.sql" "$SQL_DIR/40_plan.sql"
} > "$OUT/00-environment.log" 2>&1

# ---------------------------------------------------------------------------
# 01 — clean apply, one transaction per file
# ---------------------------------------------------------------------------
apply_set() {
  db=$1
  log=$2
  shift 2
  for f in "$@"; do
    printf '### %s\n' "$(basename "$f")" >> "$log"
    $PSQL -d "$db" -v ON_ERROR_STOP=1 --single-transaction -f "$f" >> "$log" 2>&1
    rc=$?
    printf '### exit=%s %s\n' "$rc" "$(basename "$f")" >> "$log"
    if [ "$rc" -ne 0 ]; then
      printf '### APPLY_ABORTED rc=%s file=%s\n' "$rc" "$f" >> "$log"
      return "$rc"
    fi
  done
  printf '### APPLY_COMPLETE\n' >> "$log"
  return 0
}

MIGRATIONS=("$MIG_DIR"/*.sql)
say "migration_files=${#MIGRATIONS[@]}"
say "clean_apply_started=1"

reset_db m1_clean
apply_set m1_clean "$OUT/01-clean-apply.log" "$SQL_DIR/00_stubs.sql" "${MIGRATIONS[@]}"
APPLY_RC=$?
say "clean_apply_rc=$APPLY_RC"
if [ "$APPLY_RC" -ne 0 ]; then
  say "overall=FAIL"
  exit 1
fi
VECTOR_VERSION=$(q m1_clean -c "select extversion from pg_extension where extname = 'vector'")
say "vector_version=$VECTOR_VERSION"

# ---------------------------------------------------------------------------
# 02 — regression suites (no outer transaction; the suites contain their own)
# ---------------------------------------------------------------------------
TOTAL_OK=0
TOTAL_FAIL=0
TOTAL_ERR=0
run_suite() {
  name=$1
  file=$2
  out=$($PSQL -d m1_clean -v ON_ERROR_STOP=1 -f "$file" 2>&1)
  rc=$?
  printf '%s\n' "$out" >> "$OUT/02-suites.log"
  ok=$(printf '%s\n' "$out" | grep -cE 'NOTICE:.*ok:' || true)
  fl=$(printf '%s\n' "$out" | grep -c 'FAIL:' || true)
  er=$(printf '%s\n' "$out" | grep -cE '^ERROR:' || true)
  printf '### suite=%s rc=%s ok=%s fail=%s error=%s\n' "$name" "$rc" "$ok" "$fl" "$er" >> "$OUT/02-suites.log"
  say "suite_$name rc=$rc ok=$ok fail=$fl error=$er"
  TOTAL_OK=$((TOTAL_OK + ok))
  TOTAL_FAIL=$((TOTAL_FAIL + fl))
  TOTAL_ERR=$((TOTAL_ERR + er))
  if [ "$rc" -ne 0 ] || [ "$fl" -ne 0 ] || [ "$er" -ne 0 ]; then
    fail "suite $name"
  fi
}
run_suite 20_behaviour "$SQL_DIR/20_behaviour.sql"
run_suite 30_structure "$SQL_DIR/30_structure.sql"
run_suite 40_plan "$SQL_DIR/40_plan.sql"
run_suite r1_privilege "$R1_TEST"
say "assertions_ok=$TOTAL_OK assertions_fail=$TOTAL_FAIL sql_errors=$TOTAL_ERR"
if [ "$TOTAL_OK" -ne 100 ]; then
  fail "expected 100 assertions, got $TOTAL_OK"
fi

# ---------------------------------------------------------------------------
# 03 — rerun probe
# ---------------------------------------------------------------------------
# The set is not rerunnable as a unit. Each file is re-applied once, in its own
# transaction, to a CLONE of the clean database, with an object snapshot before
# and after. A non-zero exit must leave the snapshot unchanged.
say "rerun_probe_started=1"
# Build the rerun database from scratch rather than cloning m1_clean: the
# behaviour suite leaves four permanent test_* helper functions in public,
# which would make the object counts ambiguous.
reset_db m1_rerun
apply_set m1_rerun "$OUT/03-rerun-probe.log" "$SQL_DIR/00_stubs.sql" "${MIGRATIONS[@]}"
RERUN_PREP_RC=$?
say "rerun_prepare_rc=$RERUN_PREP_RC"
if [ "$RERUN_PREP_RC" -ne 0 ]; then
  fail "fresh apply for rerun probe"
else
  for f in "${MIGRATIONS[@]}"; do
    base=$(basename "$f")
    before=$(snapshot m1_rerun)
    out=$($PSQL -d m1_rerun -v ON_ERROR_STOP=1 -v VERBOSITY=verbose --single-transaction -f "$f" 2>&1)
    rc=$?
    after=$(snapshot m1_rerun)
    err=$(printf '%s\n' "$out" | grep -m1 'ERROR:' || true)
    unchanged=no
    [ "$before" = "$after" ] && unchanged=yes
    printf '### rerun %s rc=%s unchanged=%s\n' "$base" "$rc" "$unchanged" >> "$OUT/03-rerun-probe.log"
    [ -n "$err" ] && printf '### first_error %s\n' "$err" >> "$OUT/03-rerun-probe.log"
    printf '### snapshot_before %s\n### snapshot_after  %s\n' "$before" "$after" >> "$OUT/03-rerun-probe.log"
    if [ "$unchanged" != yes ]; then
      fail "rerun of $base changed state"
    fi
    # Expected from static analysis: 1 and 6 are idempotent; the rest are not.
    case "$base" in
      20261128120000_extensions_and_roles.sql|20261128120500_grants.sql)
        [ "$rc" -eq 0 ] || fail "rerun of $base should succeed, rc=$rc" ;;
      *)
        [ "$rc" -ne 0 ] || fail "rerun of $base should fail, rc=$rc" ;;
    esac
  done
fi

# ---------------------------------------------------------------------------
# 04 — failure injection
# ---------------------------------------------------------------------------
say "failure_injection_started=1"

inject() {
  src=$1
  dst=$2
  cp "$src" "$dst"
  printf '\n-- injected failure for R2 evidence: must roll back the whole file\nselect 1 / 0;\n' >> "$dst"
}

# Case A: DDL-heavy file. Migration 2 creates all four tables and an index.
# A failure after the last statement must leave zero public tables and leave
# migration 1's roles/extension/schema grant intact.
reset_db m1_fail_tables
apply_set m1_fail_tables "$OUT/04-failure-injection.log" "$SQL_DIR/00_stubs.sql" "${MIGRATIONS[0]}"
CASE_A_PRE_RC=$?
inject "${MIGRATIONS[1]}" "$WORK/fail/20261128120100_tables.sql"
printf '### injected %s\n' "$(basename "$WORK/fail/20261128120100_tables.sql")" >> "$OUT/04-failure-injection.log"
out=$($PSQL -d m1_fail_tables -v ON_ERROR_STOP=1 -v VERBOSITY=verbose --single-transaction -f "$WORK/fail/20261128120100_tables.sql" 2>&1)
rc=$?
printf '%s\n' "$out" >> "$OUT/04-failure-injection.log"
printf '### failure_tables rc=%s\n' "$rc" >> "$OUT/04-failure-injection.log"
case_a_tables=$(q m1_fail_tables -c "select count(*) from pg_tables where schemaname='public'")
case_a_roles=$(q m1_fail_tables -c "select count(*) from pg_roles where rolname in ('app_user','app_worker')")
case_a_vector=$(q m1_fail_tables -c "select count(*) from pg_extension where extname='vector'")
case_a_usage=$(q m1_fail_tables -c "select has_schema_privilege('app_user','public','usage')")
say "failure_tables pre_rc=$CASE_A_PRE_RC rc=$rc tables=$case_a_tables roles=$case_a_roles vector=$case_a_vector public_usage=$case_a_usage"
[ "$rc" -eq 3 ] || fail "failure_tables rc=$rc (expected 3)"
printf '%s\n' "$out" | grep -q 'division by zero' || fail "failure_tables missing injected division by zero"
[ "$case_a_tables" -eq 0 ] || fail "failure_tables left $case_a_tables tables"
[ "$case_a_roles" -eq 2 ] || fail "failure_tables roles=$case_a_roles"
[ "$case_a_vector" -eq 1 ] || fail "failure_tables vector=$case_a_vector"
[ "$case_a_usage" = t ] || fail "failure_tables public usage=$case_a_usage"

# Case B: grant-heavy file. Migrations 1-5 create objects but no table grants.
# A failure at the end of migration 6 must leave zero table grants and zero
# default ACLs, while the 4 tables and 16 policies from earlier files remain.
reset_db m1_fail_grants
apply_set m1_fail_grants "$OUT/04-failure-injection.log" "$SQL_DIR/00_stubs.sql" \
  "${MIGRATIONS[0]}" "${MIGRATIONS[1]}" "${MIGRATIONS[2]}" "${MIGRATIONS[3]}" "${MIGRATIONS[4]}"
CASE_B_PRE_RC=$?
before_grants=$(q m1_fail_grants -c "select count(*) from information_schema.role_table_grants where grantee in ('app_user','app_worker')")
before_acls=$(q m1_fail_grants -c "select count(*) from pg_default_acl")
inject "${MIGRATIONS[5]}" "$WORK/fail/20261128120500_grants.sql"
printf '### injected %s\n' "$(basename "$WORK/fail/20261128120500_grants.sql")" >> "$OUT/04-failure-injection.log"
out=$($PSQL -d m1_fail_grants -v ON_ERROR_STOP=1 -v VERBOSITY=verbose --single-transaction -f "$WORK/fail/20261128120500_grants.sql" 2>&1)
rc=$?
printf '%s\n' "$out" >> "$OUT/04-failure-injection.log"
printf '### failure_grants rc=%s\n' "$rc" >> "$OUT/04-failure-injection.log"
case_b_grants=$(q m1_fail_grants -c "select count(*) from information_schema.role_table_grants where grantee in ('app_user','app_worker')")
case_b_acls=$(q m1_fail_grants -c "select count(*) from pg_default_acl")
case_b_tables=$(q m1_fail_grants -c "select count(*) from pg_tables where schemaname='public'")
case_b_policies=$(q m1_fail_grants -c "select count(*) from pg_policies where schemaname='public'")
say "failure_grants pre_rc=$CASE_B_PRE_RC rc=$rc grants_before=$before_grants grants=$case_b_grants default_acls_before=$before_acls default_acls=$case_b_acls tables=$case_b_tables policies=$case_b_policies"
[ "$rc" -eq 3 ] || fail "failure_grants rc=$rc (expected 3)"
printf '%s\n' "$out" | grep -q 'division by zero' || fail "failure_grants missing injected division by zero"
[ "$case_b_grants" -eq 0 ] || fail "failure_grants left $case_b_grants grants"
[ "$case_b_acls" -eq 0 ] || fail "failure_grants left $case_b_acls default ACLs"
[ "$case_b_tables" -eq 4 ] || fail "failure_grants earlier tables=$case_b_tables"
[ "$case_b_policies" -eq 16 ] || fail "failure_grants earlier policies=$case_b_policies"

# ---------------------------------------------------------------------------
# 05 — summary
# ---------------------------------------------------------------------------
say "overall=$RESULT"
[ "$RESULT" = PASS ]
