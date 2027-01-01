import React, { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Copy, KeyRound, Loader2, RefreshCw, UserPlus, X } from 'lucide-react';
import { api, ApiError, ensureCsrf } from '@/lib/api';
import { arr, MISSING, stamp } from '@/lib/format';
import { AuthUser, useAuth } from '@/hooks/useAuth';
import { useToast } from '@/components/ToastProvider';
import { Badge } from '@/components/ui/Badge';
import { SectionCard } from '@/components/ui/Card';
import { DataTable, TableColumn } from '@/components/ui/DataTable';
import { StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';

const PASSWORD_ALPHABET = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789';

function generateStrongPassword(length = 16): string {
  const alphabetLen = PASSWORD_ALPHABET.length;
  const maxValid = Math.floor(256 / alphabetLen) * alphabetLen;
  const chars: string[] = [];
  const buf = new Uint8Array(length * 2);
  while (chars.length < length) {
    globalThis.crypto.getRandomValues(buf);
    for (let i = 0; i < buf.length && chars.length < length; i += 1) {
      const byte = buf[i];
      if (byte < maxValid) {
        chars.push(PASSWORD_ALPHABET[byte % alphabetLen]);
      }
    }
  }
  return chars.join('');
}

async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fallback below
  }
  try {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.setAttribute('readonly', 'readonly');
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

export function UserManagementSection() {
  const { user: currentUser } = useAuth();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const [createOpen, setCreateOpen] = useState(false);
  const [resetTarget, setResetTarget] = useState<AuthUser | null>(null);
  const [busyUserId, setBusyUserId] = useState<number | null>(null);

  const usersQuery = useQuery({
    queryKey: ['auth', 'users'],
    queryFn: ({ signal }) => api.authUsersList({ signal }),
    staleTime: 30_000,
  });

  const usersRaw = usersQuery.data?.data;
  const users = Array.isArray(usersRaw)
    ? arr<AuthUser>(usersRaw)
    : arr<AuthUser>((usersRaw as { items?: unknown[]; users?: unknown[] } | null)?.items ?? (usersRaw as { users?: unknown[] } | null)?.users);

  const refreshUsers = () => {
    queryClient.invalidateQueries({ queryKey: ['auth', 'users'] });
  };

  const handleToggleActive = async (target: AuthUser) => {
    if (target.id == null) return;
    if (currentUser && target.id === currentUser.id) return;
    const nextActive = !target.is_active;
    setBusyUserId(target.id);
    try {
      await ensureCsrf();
      await api.authUsersUpdate(target.id, { is_active: nextActive });
      toast(`已${nextActive ? '启用' : '禁用'}账户 ${target.username}`, 'success');
      refreshUsers();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : '更新账户状态失败', 'error');
    } finally {
      setBusyUserId(null);
    }
  };

  const columns: TableColumn<AuthUser>[] = [
    {
      key: 'username',
      label: '用户名',
      render: (r) => (
        <div className="inline-flex items-center gap-1.5">
          <span className="font-mono font-semibold text-ink">{r.username}</span>
          {currentUser && currentUser.username === r.username && (
            <Badge label="当前" tone="info" />
          )}
        </div>
      ),
    },
    {
      key: 'display_name',
      label: '显示名称',
      render: (r) => <span className="text-ink-2">{r.display_name || MISSING}</span>,
    },
    {
      key: 'role',
      label: '角色',
      align: 'center',
      render: (r) =>
        r.role === 'root' ? <Badge label="root" tone="info" /> : <Badge label="普通用户" tone="idle" />,
    },
    {
      key: 'is_active',
      label: '状态',
      align: 'center',
      render: (r) =>
        r.is_active ? <Badge label="启用" tone="good" /> : <Badge label="已禁用" tone="bad" />,
    },
    {
      key: 'last_login_at',
      label: '最近登录时间',
      render: (r) => (
        <span className="font-mono text-ink-3">{r.last_login_at ? stamp(r.last_login_at) : '从未登录'}</span>
      ),
    },
    {
      key: 'ops',
      label: '操作',
      align: 'right',
      render: (r) => {
        if (r.id == null) return MISSING;
        const isSelf = Boolean(currentUser && (currentUser.id === r.id || currentUser.username === r.username));
        const busy = busyUserId === r.id;
        return (
          <div className="inline-flex items-center gap-1.5">
            <button
              type="button"
              disabled={isSelf || busy}
              title={isSelf ? '不能禁用当前登录的管理员账户' : r.is_active ? '禁用此账户' : '重新启用此账户'}
              onClick={() => handleToggleActive(r)}
              className="rounded-[5px] border border-border-strong bg-surface px-2 py-0.5 text-[11px] font-medium text-ink hover:bg-surface-2 disabled:cursor-not-allowed disabled:opacity-45"
            >
              {busy ? '处理中…' : r.is_active ? '禁用' : '启用'}
            </button>
            <button
              type="button"
              onClick={() => setResetTarget(r)}
              className="inline-flex items-center gap-1 rounded-[5px] border border-border-strong bg-surface px-2 py-0.5 text-[11px] font-medium text-ink hover:bg-surface-2"
            >
              <KeyRound className="h-3 w-3" aria-hidden="true" />
              重置密码
            </button>
          </div>
        );
      },
    },
  ];

  return (
    <>
      <SectionCard
        id="user-management-section"
        title="用户与权限管理"
        subtitle={`共 ${users.length} 个账户 · 仅 root 管理员可创建、禁用与重置密码`}
        actions={
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => usersQuery.refetch()}
              disabled={usersQuery.isFetching}
              className="inline-flex items-center gap-1 rounded-control border border-border-strong bg-surface px-2.5 py-1.5 text-xs font-medium text-ink hover:bg-surface-2"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${usersQuery.isFetching ? 'animate-spin' : ''}`} aria-hidden="true" />
              刷新
            </button>
            <button
              type="button"
              onClick={() => setCreateOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover"
            >
              <UserPlus className="h-3.5 w-3.5" aria-hidden="true" />
              新建账户
            </button>
          </div>
        }
        bodyClassName="p-0"
      >
        {usersQuery.isLoading && !usersQuery.data ? (
          <div className="p-4">
            <StateLoading mode="table" text="正在加载账户列表…" />
          </div>
        ) : usersQuery.isError && !usersQuery.data ? (
          <div className="p-4">
            <StateError error={usersQuery.error} title="账户列表加载失败" onRetry={() => usersQuery.refetch()} />
          </div>
        ) : (
          <DataTable
            columns={columns}
            rows={users}
            density="compact"
            empty={
              <div className="p-4">
                <StateEmpty title="暂无用户记录" />
              </div>
            }
          />
        )}
      </SectionCard>

      <CreateUserModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={refreshUsers}
      />

      <ResetPasswordModal
        user={resetTarget}
        onClose={() => setResetTarget(null)}
      />
    </>
  );
}

interface CreateUserModalProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly onCreated: () => void;
}

function CreateUserModal({ open, onClose, onCreated }: Readonly<CreateUserModalProps>) {
  const { toast } = useToast();

  const [username, setUsername] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [role, setRole] = useState<'user' | 'root'>('user');
  const [password, setPassword] = useState('');
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  useEffect(() => {
    if (!open) return;
    setUsername('');
    setDisplayName('');
    setRole('user');
    setPassword('');
    setErrorMsg('');
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  const inputCls =
    'h-9 w-full rounded-control border border-border-strong bg-surface px-3 text-xs text-ink focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent';
  const labelCls = 'block text-xs font-medium text-ink-2 mb-1';

  const handleGenerate = () => {
    setPassword(generateStrongPassword(16));
    setErrorMsg('');
  };

  const handleCopyCredentials = async () => {
    const text = `用户名: ${username.trim() || '(未填写)'}\n密码: ${password || '(未填写)'}`;
    const ok = await copyText(text);
    toast(ok ? '已复制登录凭证到剪贴板' : '复制失败，请手动复制', ok ? 'success' : 'warn');
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    const cleanUser = username.trim();
    if (!cleanUser) {
      setErrorMsg('请输入用户名');
      return;
    }
    if (password.length < 8) {
      setErrorMsg('初始密码长度至少为 8 位');
      return;
    }
    setSaving(true);
    try {
      await ensureCsrf();
      await api.authUsersCreate({
        username: cleanUser,
        password,
        display_name: displayName.trim() || cleanUser,
        role,
      });
      toast(`已创建账户 ${cleanUser}`, 'success');
      onCreated();
      onClose();
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '创建账户失败';
      setErrorMsg(msg);
      toast(msg, 'error');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-label="新建账户"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-md rounded-card border border-border-strong bg-surface shadow-drawer">
        <header className="flex items-center justify-between border-b border-border px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold text-ink">新建账户</h2>
            <p className="text-[11px] text-ink-3">创建后可将用户名和初始密码复制发送给成员</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭弹窗"
            className="rounded-control border border-border p-1 text-ink-2 hover:bg-surface-2 hover:text-ink"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </header>

        <form onSubmit={handleSubmit} className="p-4 space-y-3.5">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="cu-username" className={labelCls}>
                用户名 *
              </label>
              <input
                id="cu-username"
                type="text"
                autoFocus
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="如 alice"
                className={`${inputCls} font-mono`}
              />
            </div>
            <div>
              <label htmlFor="cu-display" className={labelCls}>
                显示名称
              </label>
              <input
                id="cu-display"
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="可选，默认同用户名"
                className={inputCls}
              />
            </div>
          </div>

          <div>
            <label htmlFor="cu-role" className={labelCls}>
              角色
            </label>
            <select
              id="cu-role"
              value={role}
              onChange={(e) => setRole(e.target.value === 'root' ? 'root' : 'user')}
              className={inputCls}
            >
              <option value="user">user（普通用户：独立实盘网格）</option>
              <option value="root">root（管理员：含运维与账户管理）</option>
            </select>
          </div>

          <div>
            <div className="mb-1 flex items-center justify-between gap-2">
              <label htmlFor="cu-password" className="text-xs font-medium text-ink-2">
                初始密码 *（至少 8 位）
              </label>
              <div className="inline-flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={handleGenerate}
                  className="rounded-[5px] border border-border-strong bg-surface-2 px-2 py-0.5 text-[11px] font-medium text-ink hover:bg-surface"
                >
                  生成强密码
                </button>
                <button
                  type="button"
                  disabled={!password}
                  onClick={handleCopyCredentials}
                  className="inline-flex items-center gap-1 rounded-[5px] border border-border-strong bg-surface px-2 py-0.5 text-[11px] font-medium text-ink hover:bg-surface-2 disabled:opacity-45"
                >
                  <Copy className="h-3 w-3" aria-hidden="true" />
                  复制凭证
                </button>
              </div>
            </div>
            <input
              id="cu-password"
              type="text"
              autoComplete="off"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="输入或点击生成 16 位强密码"
              className={`${inputCls} font-mono`}
            />
          </div>

          {errorMsg && (
            <div role="alert" className="rounded-control border border-danger/40 bg-danger-soft px-3 py-2 text-xs text-danger">
              {errorMsg}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 border-t border-border pt-3">
            <button
              type="button"
              onClick={onClose}
              className="rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink-2 hover:bg-surface-2"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-1.5 rounded-control bg-accent px-4 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
              <span>{saving ? '创建中…' : '确认创建'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

interface ResetPasswordModalProps {
  readonly user: AuthUser | null;
  readonly onClose: () => void;
}

function ResetPasswordModal({ user, onClose }: Readonly<ResetPasswordModalProps>) {
  const { toast } = useToast();

  const [newPassword, setNewPassword] = useState('');
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  useEffect(() => {
    if (!user) return;
    setNewPassword('');
    setErrorMsg('');
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [user, onClose]);

  if (!user) return null;

  const inputCls =
    'h-9 w-full rounded-control border border-border-strong bg-surface px-3 font-mono text-xs text-ink focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent';

  const handleGenerate = () => {
    setNewPassword(generateStrongPassword(16));
    setErrorMsg('');
  };

  const handleCopyPassword = async () => {
    const ok = await copyText(newPassword);
    toast(ok ? '已复制新密码到剪贴板' : '复制失败，请手动复制', ok ? 'success' : 'warn');
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    if (user.id == null) {
      setErrorMsg('目标账户 ID 缺失');
      return;
    }
    if (newPassword.length < 8) {
      setErrorMsg('新密码长度至少为 8 位');
      return;
    }
    setSaving(true);
    try {
      await ensureCsrf();
      await api.authUsersResetPassword(user.id, { new_password: newPassword });
      toast(`已重置 ${user.username} 的登录密码`, 'success');
      onClose();
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '重置密码失败';
      setErrorMsg(msg);
      toast(msg, 'error');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-label="重置密码"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-sm rounded-card border border-border-strong bg-surface shadow-drawer">
        <header className="flex items-center justify-between border-b border-border px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold text-ink">重置登录密码</h2>
            <p className="font-mono text-[11px] text-ink-3">目标账户：{user.username}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭弹窗"
            className="rounded-control border border-border p-1 text-ink-2 hover:bg-surface-2 hover:text-ink"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </header>

        <form onSubmit={handleSubmit} className="p-4 space-y-3.5">
          <div>
            <div className="mb-1 flex items-center justify-between gap-2">
              <label htmlFor="rp-password" className="text-xs font-medium text-ink-2">
                新密码（至少 8 位）
              </label>
              <div className="inline-flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={handleGenerate}
                  className="rounded-[5px] border border-border-strong bg-surface-2 px-2 py-0.5 text-[11px] font-medium text-ink hover:bg-surface"
                >
                  生成强密码
                </button>
                <button
                  type="button"
                  disabled={!newPassword}
                  onClick={handleCopyPassword}
                  className="inline-flex items-center gap-1 rounded-[5px] border border-border-strong bg-surface px-2 py-0.5 text-[11px] font-medium text-ink hover:bg-surface-2 disabled:opacity-45"
                >
                  <Copy className="h-3 w-3" aria-hidden="true" />
                  复制密码
                </button>
              </div>
            </div>
            <input
              id="rp-password"
              type="text"
              autoComplete="off"
              autoFocus
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="输入或点击生成 16 位强密码"
              className={inputCls}
            />
          </div>

          {errorMsg && (
            <div role="alert" className="rounded-control border border-danger/40 bg-danger-soft px-3 py-2 text-xs text-danger">
              {errorMsg}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 border-t border-border pt-3">
            <button
              type="button"
              onClick={onClose}
              className="rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink-2 hover:bg-surface-2"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-1.5 rounded-control bg-accent px-4 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
              <span>{saving ? '提交中…' : '确认重置'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
