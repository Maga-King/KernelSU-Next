/* Host fixture: all dispatch slots and pages are ordinary process memory.
 * Production getters, setters and callbacks are inserted by test_query_only.py.
 */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

typedef uint64_t u64;
typedef uint32_t u32;
typedef uint16_t u16;
struct inode { int unused; };
struct page { int unused; };
struct file { void *private_data; };
struct av_decision { u32 allowed, auditallow, auditdeny, seqno, flags; };
typedef ssize_t (*write_op_fn)(struct file *, char *, size_t);
typedef int (*sel_open_handle_status_fn)(struct inode *, struct file *);
struct file_operations { sel_open_handle_status_fn open; };
enum { SEL_CONTEXT, SEL_ACCESS };
enum { KSU_PATCH_TEXT_FLUSH_DCACHE = 1, SIMPLE_TRANSACTION_LIMIT = 4096 };
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, v) ((x) = (v))
#define smp_load_acquire(p) (*(p))
#define smp_store_release(p, v) (*(p) = (v))
#define static_branch_unlikely(p) (*(p))
#define pr_err(...) ((void)sizeof(printf(__VA_ARGS__)))
#define pr_warn(...) ((void)0)
#define pr_info(...) ((void)0)

static bool ksu_selinux_hide_requested, ksu_selinux_hide_running, ksu_selinux_hide_keep_backup;
static bool context_installed, access_installed, status_installed, fake_status_initialize_key;
static int selinux_hide_mutex;
static void mutex_lock(int *m) { assert(!*m); *m = 1; }
static void mutex_unlock(int *m) { assert(*m); *m = 0; }
static struct page original_page, other_page, *fake_status = &other_page;
static void *backup_sepolicy = &other_page;
static write_op_fn *selinux_write_op, *context_write, *access_write, orig_context_write, orig_access_write;
static sel_open_handle_status_fn orig_sel_open_handle_status, *sel_open_handle_status_slot;
static void *security_dump_masked_av_fn, *context_struct_compute_av_fn;

static ssize_t native_context(struct file *f, char *b, size_t n)
{ assert(f && b && n == 1); return -EINVAL; }
static ssize_t native_access(struct file *f, char *b, size_t n)
{ assert(f && b && n == 1); return 17; }
static int native_status(struct inode *i, struct file *f)
{ assert(i && f); f->private_data = &original_page; return 0; }
/* Separate owners can still delegate to the same native implementation. */
static ssize_t other_context(struct file *f, char *b, size_t n) { return native_context(f, b, n); }
static int other_status(struct inode *i, struct file *f) { return native_status(i, f); }
static write_op_fn ops[] = {native_context, native_access}, queued_writes[2];
static struct file_operations status_ops = {native_status};
static sel_open_handle_status_fn queued_status;
static bool scope = true, fail_access_install, fail_context_restore;
static bool missing_status_symbol;
static int status_install_error, status_restore_error;
static unsigned int patches;
static void *find_kernel_symbol_exact(const char *name)
{
    if (!strcmp(name, "write_op")) return ops;
    if (!strcmp(name, "sel_handle_status_ops")) return missing_status_symbol ? NULL : &status_ops;
    return NULL;
}

static bool should_spoof_query(void) { return scope; }
static bool context_needs_native_validation(const char *s, size_t n) { (void)s; (void)n; return false; }
/* Active reads stop at the access check. This suite only exercises dispatch. */
#define ksu_avc_has_perm_compat(...) (-EACCES)
static int unexpected_policy_call(const void *unused, ...) { (void)unused; abort(); }
#define security_context_to_sid_with_policy(...) unexpected_policy_call(__VA_ARGS__)
#define security_sid_to_context_with_policy(...) unexpected_policy_call(__VA_ARGS__)
#define security_compute_av_user_with_policy(...) unexpected_policy_call(__VA_ARGS__)
#define initialize_fake_status() abort()
#define SECSID_NULL 0
#define GFP_KERNEL 0
#define kfree free
#define kzalloc(n, flags) calloc(1, (n))
#define scnprintf snprintf

static struct file file;
static struct inode inode;
static char buf[1];
static void expect_native(write_op_fn context, write_op_fn access, sel_open_handle_status_fn status)
{
    assert(context(&file, buf, sizeof(buf)) == -EINVAL);
    assert(access(&file, buf, sizeof(buf)) == 17);
    file.private_data = NULL;
    assert(status(&inode, &file) == 0 && file.private_data == &original_page);
}

/* Keep the published pointers to model a dispatcher that paused after loading
 * its target. Invoke current slots during partial transitions, too.
 */
static int ksu_patch_text(void *dst, void *src, size_t size, int flags)
{
    assert(flags == KSU_PATCH_TEXT_FLUSH_DCACHE);
    ++patches;
    if (dst == &status_ops.open) {
        sel_open_handle_status_fn next = *(sel_open_handle_status_fn *)src;
        assert(size == sizeof(next));
        if (next == native_status && status_restore_error) return status_restore_error;
        if (next != native_status && status_install_error) return status_install_error;
        if (next != native_status) queued_status = next;
    } else {
        write_op_fn next = *(write_op_fn *)src;
        int index = dst == &ops[SEL_CONTEXT] ? SEL_CONTEXT : SEL_ACCESS;
        assert(dst == &ops[index] && size == sizeof(next));
        if (index == SEL_ACCESS && next != native_access && fail_access_install) return -EIO;
        if (index == SEL_CONTEXT && next == native_context && fail_context_restore) return -EIO;
        if (next != native_context && next != native_access) queued_writes[index] = next;
    }
    memcpy(dst, src, size);
    expect_native(ops[SEL_CONTEXT], ops[SEL_ACCESS], status_ops.open);
    return 0;
}

/* PRODUCTION_FUNCTIONS */

static u64 saved_request(void)
{
    u64 value = 7;
    assert(!selinux_hide_feature_get(&value));
    return value;
}
static void expect_active(void)
{
    assert(ops[SEL_CONTEXT](&file, buf, sizeof(buf)) == -EACCES);
    assert(ops[SEL_ACCESS](&file, buf, sizeof(buf)) == -EACCES);
    file.private_data = NULL;
    assert(status_ops.open(&inode, &file) == 0 && file.private_data == &other_page);
    scope = false;
    expect_native(ops[SEL_CONTEXT], ops[SEL_ACCESS], status_ops.open);
    scope = true;
}
static void expect_restored(void)
{
    assert(ops[SEL_CONTEXT] == native_context && ops[SEL_ACCESS] == native_access);
    assert(status_ops.open == native_status);
}

int main(int argc, char **argv)
{
    assert(argc == 2 && saved_request() == 0);
    if (!strcmp(argv[1], "status_unavailable")) {
        missing_status_symbol = true;
        assert(hook_selinux_status_open() == -ENOSYS);
        assert(selinux_hide_feature_set(1) == -ENOSYS && saved_request() == 0);
        missing_status_symbol = false;
        status_install_error = -EIO;
        assert(selinux_hide_feature_set(1) == -EIO && saved_request() == 0);
        status_install_error = -EAGAIN;
        assert(selinux_hide_feature_set(1) == -EBUSY && saved_request() == 0);
        expect_restored();
        expect_native(ops[SEL_CONTEXT], ops[SEL_ACCESS], status_ops.open);
        return 0;
    }
    assert(!hook_selinux_status_open()); /* Init observes native first open before any request. */
    assert(status_ops.open != native_status);
    expect_native(ops[SEL_CONTEXT], ops[SEL_ACCESS], status_ops.open);
    if (!strcmp(argv[1], "deferred")) {
        backup_sepolicy = NULL;
        assert(selinux_hide_feature_set(1) == -EAGAIN);
        u64 next_boot = saved_request();
        assert(next_boot == 1);
        expect_native(ops[SEL_CONTEXT], ops[SEL_ACCESS], status_ops.open);
        assert(!selinux_hide_feature_set(0) && saved_request() == 0);
        expect_restored();
        backup_sepolicy = &other_page;
        assert(!selinux_hide_feature_set(next_boot));
        expect_active();
    } else if (!strcmp(argv[1], "rollback")) {
        fail_access_install = fail_context_restore = true;
        assert(selinux_hide_feature_set(1) == -EIO && saved_request() == 0);
        assert(ops[SEL_CONTEXT] != native_context && status_ops.open == native_status);
        expect_native(ops[SEL_CONTEXT], ops[SEL_ACCESS], queued_status);
        fail_access_install = fail_context_restore = false;
        assert(!selinux_hide_feature_set(0) && saved_request() == 0);
        expect_restored();
        expect_native(queued_writes[SEL_CONTEXT], native_access, queued_status);
    } else if (!strcmp(argv[1], "status_takeover")) {
        /* The initial observer was replaced before the first explicit enable. */
        status_ops.open = other_status;
        unsigned int before = patches;
        assert(selinux_hide_feature_set(1) == -EBUSY && saved_request() == 0 && before == patches);
        assert(status_ops.open == other_status && ops[SEL_CONTEXT] == native_context && ops[SEL_ACCESS] == native_access);
        expect_native(ops[SEL_CONTEXT], ops[SEL_ACCESS], queued_status);
        status_ops.open = queued_status;
        assert(!selinux_hide_feature_set(1) && saved_request() == 1);
        expect_active();
        /* Losing the status slot after activation is reported upon another request. */
        status_ops.open = other_status;
        assert(selinux_hide_feature_set(1) == -EBUSY && saved_request() == 1);
        assert(status_ops.open == other_status && ops[SEL_CONTEXT] == native_context && ops[SEL_ACCESS] == native_access);
        expect_native(queued_writes[SEL_CONTEXT], queued_writes[SEL_ACCESS], queued_status);
    } else if (!strcmp(argv[1], "changed_owner")) {
        assert(!selinux_hide_feature_set(1));
        ops[SEL_CONTEXT] = other_context;
        ops[SEL_ACCESS] = native_access; /* Already restored elsewhere. */
        status_ops.open = other_status;
        unsigned int before = patches;
        assert(selinux_hide_feature_set(0) == -EBUSY && patches == before);
        assert(ops[SEL_CONTEXT] == other_context && status_ops.open == other_status);
        expect_native(queued_writes[SEL_CONTEXT], queued_writes[SEL_ACCESS], queued_status);
        assert(selinux_hide_feature_set(0) == -EBUSY && patches == before);
        ops[SEL_CONTEXT] = queued_writes[SEL_CONTEXT];
        status_ops.open = native_status;
        assert(!selinux_hide_feature_set(0) && patches == before + 1);
        expect_restored();
    } else {
        assert(!selinux_hide_feature_set(1) && saved_request() == 1);
        expect_active();
        if (!strcmp(argv[1], "toggle")) {
            assert(!selinux_hide_feature_set(1));
        } else {
            bool retryable_error = !strcmp(argv[1], "restore_eagain");
            assert(retryable_error || !strcmp(argv[1], "restore_failure") || !strcmp(argv[1], "enable_retry"));
            fail_context_restore = !retryable_error;
            status_restore_error = retryable_error ? -EAGAIN : -EIO;
            assert(selinux_hide_feature_set(0) == (retryable_error ? -EBUSY : -EIO) && saved_request() == 1);
            assert(ops[SEL_ACCESS] == native_access && (ops[SEL_CONTEXT] == native_context) == retryable_error);
            expect_native(queued_writes[SEL_CONTEXT], queued_writes[SEL_ACCESS], queued_status);
            fail_context_restore = false;
            status_restore_error = 0;
            if (!strcmp(argv[1], "enable_retry")) {
                assert(!selinux_hide_feature_set(1));
                expect_active();
            }
        }
        assert(!selinux_hide_feature_set(0) && saved_request() == 0);
        expect_restored();
        expect_native(queued_writes[SEL_CONTEXT], queued_writes[SEL_ACCESS], queued_status);
        assert(!selinux_hide_feature_set(0));
        assert(!selinux_hide_feature_set(1));
        expect_active();
    }
    return 0;
}
