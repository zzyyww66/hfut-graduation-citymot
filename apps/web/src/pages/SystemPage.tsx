import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { Circle, FileText, Key, Lock, Pencil, Plus, Shield, Trash, User as UserIcon, Users } from "lucide-react";
import {
  Alert, Badge, Button, Card, CardBody, CardHeader, Drawer, EmptyState, HealthBar,
  Field, PageHeader, RelativeTime, Skeleton, StatusDot, Tab, TabList, TabPanel, Tabs,
  TextInput,
} from "../ui";
import { EChart } from "../ui/chart/EChart";
import { chartPalette } from "../ui/chart/echartsTheme";
import { useAuth } from "../auth/AuthProvider";
import { createUser, listAuditLogs, listPermissions, listRoles, listUsers } from "../system/systemApi";
import type { SystemAuditLog, SystemPermission, SystemRole, SystemUser } from "../system/systemApi";
import styles from "./SystemPage.module.css";

type SystemPageProps = { accessToken: string };
type TabKey = "users" | "roles" | "permissions" | "audit";
type RoleTone = "neutral" | "primary" | "info" | "danger" | "warning";
type ActionTone = "create" | "update" | "delete" | "auth" | "default";
type GrantMode = "role" | "custom";
type SystemTabDefinition = { key: TabKey; label: string; icon: ReactNode; count: number };
type UserDraft = {
  displayName: string;
  email: string;
  grantMode: GrantMode;
  isActive: boolean;
  password: string;
  permissionSlugs: string[];
  roleSlugs: string[];
};

// ── Utilities ─────────────────────────────────────────────────────
function initials(name: string): string {
  if (!name) return "?";
  const parts = name.trim().split(/\s+/);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0] ?? ""}${parts[parts.length - 1][0] ?? ""}`.toUpperCase();
}

function seedFrom(str: string): number {
  let h = 0;
  for (let i = 0; i < str.length; i += 1) h = (h * 31 + str.charCodeAt(i)) >>> 0;
  return h;
}

const AVATAR_TINTS = [
  { bg: "#eef2ff", fg: "#4f46e5" },
  { bg: "#ecfdf5", fg: "#10b981" },
  { bg: "#fffbeb", fg: "#b45309" },
  { bg: "#fef2f2", fg: "#dc2626" },
  { bg: "#f0f9ff", fg: "#0284c7" },
  { bg: "#faf5ff", fg: "#9333ea" },
];

function avatarTint(seed: string) {
  return AVATAR_TINTS[seedFrom(seed) % AVATAR_TINTS.length];
}

function roleBadgeTone(slug: string | undefined): RoleTone {
  if (!slug) return "neutral";
  if (/admin|owner|super/i.test(slug)) return "danger";
  if (/operator|editor|manager/i.test(slug)) return "primary";
  if (/viewer|guest|read/i.test(slug)) return "neutral";
  return "info";
}

const PERMISSION_GROUP_LABELS: Record<string, string> = {
  devices: "设备",
  events: "事件与统计",
  history: "历史回放",
  overview: "系统总览",
  permissions: "权限",
  realtime: "实时监控",
  roles: "角色",
  system: "系统",
  system_settings: "系统设置",
  users: "用户",
};

const PERMISSION_ACTION_LABELS: Record<string, string> = {
  manage: "管理",
  view: "查看",
};

const SYSTEM_ROLE_LABELS: Record<string, string> = {
  monitoring_operator: "监控操作员",
  system_admin: "系统管理员",
};

function displayRoleName(role: Pick<SystemRole, "name" | "slug">): string {
  if (SYSTEM_ROLE_LABELS[role.slug]) return SYSTEM_ROLE_LABELS[role.slug];
  if (role.slug.startsWith("custom_user_")) return "自定义权限";
  return role.name || role.slug;
}

function displayRoleDescription(role: SystemRole): string {
  if (role.slug === "system_admin") return "拥有用户、设备、事件和系统配置的完整管理权限。";
  if (role.slug === "monitoring_operator") return "可查看实时监控、历史回放、事件记录和统计分析。";
  if (role.slug.startsWith("custom_user_")) return "按单个账号分配的自定义权限集合。";
  return role.description;
}

function displayPermissionGroup(group: string): string {
  return PERMISSION_GROUP_LABELS[group] ?? group;
}

function displayPermissionAction(tail: string): string {
  return PERMISSION_ACTION_LABELS[tail] ?? tail;
}

function displayPermissionName(slug: string, description?: string): string {
  const [group = "", action = ""] = slug.split(":");
  const groupLabel = displayPermissionGroup(group);
  const actionLabel = displayPermissionAction(action);
  if (groupLabel !== group || actionLabel !== action) {
    return actionLabel ? `${actionLabel}${groupLabel}` : groupLabel || slug;
  }
  if (description && description !== slug && !description.includes(":")) return description;
  return actionLabel ? `${actionLabel}${groupLabel}` : groupLabel || slug;
}

function groupByPermissionDomain<T extends { slug: string }>(items: T[]): [string, T[]][] {
  const map = new Map<string, T[]>();
  for (const item of items) {
    const prefix = item.slug.split(":")[0] || "other";
    (map.get(prefix) ?? map.set(prefix, []).get(prefix)!).push(item);
  }
  return Array.from(map.entries()).sort(([a], [b]) => a.localeCompare(b));
}

function permVerbTail(slug: string): string {
  const parts = slug.includes(":") ? slug.split(":") : slug.split(".");
  return parts[parts.length - 1] || slug;
}

function permVerbTone(tail: string): RoleTone {
  if (/^(write|update|edit|patch|create|add)/.test(tail)) return "primary";
  if (/^(delete|remove|destroy|purge)/.test(tail)) return "danger";
  if (/^(admin|manage|assign)/.test(tail)) return "warning";
  return "neutral";
}

function classifyAction(raw: string): { tone: ActionTone; icon: ReactNode } {
  const a = raw.toLowerCase();
  if (/create|add|insert|register/.test(a)) return { tone: "create", icon: <Plus size={12} strokeWidth={2} /> };
  if (/update|edit|modify|rename|patch|assign/.test(a)) return { tone: "update", icon: <Pencil size={12} strokeWidth={2} /> };
  if (/delete|remove|purge|revoke/.test(a)) return { tone: "delete", icon: <Trash size={12} strokeWidth={2} /> };
  if (/login|logout|auth|token|password/.test(a)) return { tone: "auth", icon: <Lock size={12} strokeWidth={2} /> };
  return { tone: "default", icon: <Circle size={12} strokeWidth={2} /> };
}

// ── Sub-components ────────────────────────────────────────────────
function SkeletonGrid({ gridClass, count, height }: { gridClass: string; count: number; height: number }) {
  return (
    <div className={gridClass}>
      {Array.from({ length: count }).map((_, i) => (
        <Skeleton key={i} height={height} />
      ))}
    </div>
  );
}

function Avatar({ seed, label, icon }: { seed: string; label?: string; icon?: ReactNode }) {
  const tint = avatarTint(seed);
  return (
    <div
      className={`ds-avatar ${styles.avatar}`}
      style={{ background: tint.bg, color: tint.fg }}
      aria-hidden
    >
      {icon ?? (label ? initials(label) : "?")}
    </div>
  );
}

function UsersTab({
  users,
  roleSlugToName,
}: {
  users: SystemUser[];
  roleSlugToName: Map<string, string>;
}) {
  if (users.length === 0) {
    return (
      <EmptyState
        icon={<Users size={32} strokeWidth={1.5} />}
        title="暂无用户"
        hint="创建演示账号后会显示在这里。"
      />
    );
  }
  return (
    <>
      <div className={styles.userGrid}>
        {users.map((u) => {
          const primaryRole = u.roles[0];
          const primaryRoleLabel = primaryRole
            ? roleSlugToName.get(primaryRole) ?? displayRoleName({ slug: primaryRole, name: primaryRole })
            : "";
          return (
            <Card key={u.id} variant="default" className={styles.userCard}>
              <Avatar seed={u.email || u.display_name} label={u.display_name || u.email} />
              <div className={styles.userMeta}>
                <span className={styles.userName}>{u.display_name || "—"}</span>
                <span className={styles.userEmail}>{u.email}</span>
              </div>
              {primaryRole ? (
                <Badge tone={roleBadgeTone(primaryRole)} variant="soft" title={primaryRole}>{primaryRoleLabel}</Badge>
              ) : (
                <Badge tone="neutral" variant="outline">无角色</Badge>
              )}
              <div className={styles.userFoot}>
                <StatusDot tone={u.is_active ? "success" : "muted"} label={u.is_active ? "启用" : "停用"} />
                <span className={styles.userHoverTime}>
                  创建于 <RelativeTime value={u.created_at} />
                </span>
              </div>
            </Card>
          );
        })}
      </div>
    </>
  );
}

function RolesTab({
  roles,
  totalPermissions,
  onOpen,
}: {
  roles: SystemRole[];
  totalPermissions: number;
  onOpen: (id: number) => void;
}) {
  if (roles.length === 0) {
    return <EmptyState icon={<Shield size={32} strokeWidth={1.5} />} title="暂无角色" hint="在后端定义角色后，权限覆盖率会在这里展示。" />;
  }
  const divisor = totalPermissions || 1;
  return (
    <div className={styles.roleGrid}>
      {roles.map((role) => {
        const owned = role.permissions.length;
        const missing = Math.max(0, totalPermissions - owned);
        return (
          <Card key={role.id} variant="default">
            <CardBody>
              <div className={styles.roleHead}>
                <span className={styles.roleName}>{displayRoleName(role)}</span>
                <Badge tone={roleBadgeTone(role.slug)} variant="soft" title={role.slug}>内部标识</Badge>
              </div>
              {displayRoleDescription(role) ? <p className={styles.roleDesc}>{displayRoleDescription(role)}</p> : null}
              <div className={styles.roleCoverRow}>
                <span>权限覆盖</span>
                <span className={styles.roleCoverNum}>{owned} / {totalPermissions}</span>
              </div>
              <HealthBar
                segments={[
                  { key: "owned", value: owned, tone: "ok", label: "已授权" },
                  { key: "missing", value: missing, tone: "idle", label: "未授权" },
                ]}
                total={divisor}
              />
              <div className={styles.roleActions}>
                <Button size="sm" variant="ghost" onClick={() => onOpen(role.id)} leftIcon={<Key size={14} strokeWidth={2} />}>
                  查看权限
                </Button>
              </div>
            </CardBody>
          </Card>
        );
      })}
    </div>
  );
}

function PermissionsTab({ permissions }: { permissions: SystemPermission[] }) {
  if (permissions.length === 0) {
    return <EmptyState icon={<Key size={32} strokeWidth={1.5} />} title="暂无权限" hint="系统未定义任何权限项。" />;
  }
  return (
    <div className={styles.permGrid}>
      {groupByPermissionDomain(permissions).map(([group, items]) => (
        <Card key={group} variant="inset">
          <CardHeader>
            <div className={styles.permCardHead}>
              <span className={styles.permCardTitle}>{displayPermissionGroup(group)}</span>
              <Badge tone="neutral" variant="outline">{items.length}</Badge>
            </div>
          </CardHeader>
          <CardBody density="compact">
            <div className={styles.permList}>
              {items.map((p) => {
                const tail = permVerbTail(p.slug);
                return (
                  <div key={p.id} className={styles.permRow}>
                    <div className={styles.permRowText}>
                      <span className={styles.permRowName} title={p.slug}>
                        {displayPermissionName(p.slug, p.description)}
                      </span>
                    </div>
                    <Badge tone={permVerbTone(tail)} variant="outline">{displayPermissionAction(tail)}</Badge>
                  </div>
                );
              })}
            </div>
          </CardBody>
        </Card>
      ))}
    </div>
  );
}

function AuditActorCell({ actor }: { actor: SystemUser | null }) {
  if (!actor) {
    return (
      <span className={styles.auditActor}>
        <Avatar seed="system" icon={<UserIcon size={12} strokeWidth={2} />} />
        <span className={styles.auditActorSystem}>系统</span>
      </span>
    );
  }
  const name = actor.display_name || actor.email;
  return (
    <span className={styles.auditActor}>
      <Avatar seed={actor.email} label={name} />
      <span className={styles.auditActorName}>{name || `#${actor.id}`}</span>
    </span>
  );
}

function AuditTab({
  logs,
  userById,
  buckets,
}: {
  logs: SystemAuditLog[];
  userById: Map<number, SystemUser>;
  buckets: { label: string; count: number }[];
}) {
  if (logs.length === 0) {
    return <EmptyState icon={<FileText size={32} strokeWidth={1.5} />} title="暂无审计日志" hint="系统操作产生的审计记录会显示在这里。" />;
  }
  return (
    <>
      <Card variant="default" className={styles.auditChartCard}>
        <CardHeader title="最近 24 小时操作频次" sub="按小时聚合，展示最近一整天的审计事件量" />
        <CardBody density="compact">
          <EChart
            height={180}
            option={{
              grid: { left: 36, right: 12, top: 16, bottom: 28, containLabel: false },
              tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
              xAxis: {
                type: "category",
                data: buckets.map((b) => b.label),
                axisLabel: { interval: 3 },
              },
              yAxis: { type: "value", minInterval: 1 },
              series: [
                {
                  type: "bar",
                  data: buckets.map((b) => b.count),
                  itemStyle: { color: chartPalette[0], borderRadius: [3, 3, 0, 0] },
                  barWidth: "60%",
                },
              ],
              legend: { show: false },
            }}
          />
        </CardBody>
      </Card>

      <Card variant="default">
        <CardBody density="compact">
          <table className={styles.auditTable}>
            <thead>
              <tr>
                <th style={{ width: 140 }}>时间</th>
                <th style={{ width: 200 }}>操作者</th>
                <th style={{ width: 180 }}>动作</th>
                <th>资源</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((log) => {
                const actor = log.actor_user_id != null ? userById.get(log.actor_user_id) ?? null : null;
                const action = classifyAction(log.action);
                return (
                  <tr key={log.id}>
                    <td className={styles.auditTime}>
                      <RelativeTime value={log.created_at} />
                    </td>
                    <td><AuditActorCell actor={actor} /></td>
                    <td>
                      <span className={`${styles.auditAction} ${styles[`tone-${action.tone}`] ?? ""}`}>
                        {action.icon}
                        {log.action}
                      </span>
                    </td>
                    <td>
                      <span className={styles.auditResource}>{log.resource_type}</span>
                      {log.resource_id ? <span className={styles.auditResourceId}> #{log.resource_id}</span> : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </CardBody>
      </Card>
    </>
  );
}

function RoleDrawer({
  role,
  permissionSlugToDesc,
  onClose,
}: {
  role: SystemRole | null;
  permissionSlugToDesc: Map<string, string>;
  onClose: () => void;
}) {
  const title = role ? (
    <span className={styles.roleHead}>
      <span className={styles.roleName}>{displayRoleName(role)}</span>
      <Badge tone={roleBadgeTone(role.slug)} variant="soft" title={role.slug}>内部标识</Badge>
    </span>
  ) : (
    "角色权限"
  );

  const items = role
    ? role.permissions.map((slug) => ({ id: slug, slug, description: permissionSlugToDesc.get(slug) ?? "" }))
    : [];

  return (
    <Drawer open={role != null} onClose={onClose} title={title}>
      {role == null ? null : items.length === 0 ? (
        <EmptyState icon={<Key size={28} strokeWidth={1.5} />} title="该角色未分配任何权限" />
      ) : (
        groupByPermissionDomain(items).map(([group, groupItems]) => (
          <details key={group} className={styles.permGroup} open>
            <summary>
              <span>{displayPermissionGroup(group)}</span>
              <span className={styles.permGroupCount}>{groupItems.length} 项</span>
            </summary>
            <div className={styles.permGroupBody}>
              {groupItems.map((p) => {
                const tail = permVerbTail(p.slug);
                return (
                  <div key={p.slug} className={styles.permItem}>
                    <div className={styles.permItemHead}>
                      <span className={styles.permName} title={p.slug}>
                        {displayPermissionName(p.slug, p.description)}
                      </span>
                      <Badge tone={permVerbTone(tail)} variant="outline">{displayPermissionAction(tail)}</Badge>
                    </div>
                  </div>
                );
              })}
            </div>
          </details>
        ))
      )}
    </Drawer>
  );
}

function UserCreateDrawer({
  draft,
  onClose,
  onDraftChange,
  onSubmit,
  open,
  permissions,
  roles,
  submitting,
}: {
  draft: UserDraft;
  onClose: () => void;
  onDraftChange: (next: UserDraft) => void;
  onSubmit: () => void;
  open: boolean;
  permissions: SystemPermission[];
  roles: SystemRole[];
  submitting: boolean;
}) {
  const canSubmit =
    draft.email.trim().length > 0 &&
    draft.displayName.trim().length > 0 &&
    draft.password.length >= 8 &&
    (draft.grantMode === "role" ? draft.roleSlugs.length > 0 : draft.permissionSlugs.length > 0);

  const setGrantMode = (grantMode: GrantMode) => {
    onDraftChange({
      ...draft,
      grantMode,
      permissionSlugs: grantMode === "custom" ? draft.permissionSlugs : [],
      roleSlugs: grantMode === "role" ? draft.roleSlugs : [],
    });
  };

  const toggleRole = (slug: string) => {
    const next = draft.roleSlugs.includes(slug)
      ? draft.roleSlugs.filter((item) => item !== slug)
      : [...draft.roleSlugs, slug];
    onDraftChange({ ...draft, roleSlugs: next });
  };
  const togglePermission = (slug: string) => {
    const next = draft.permissionSlugs.includes(slug)
      ? draft.permissionSlugs.filter((item) => item !== slug)
      : [...draft.permissionSlugs, slug];
    onDraftChange({ ...draft, permissionSlugs: next });
  };

  return (
    <Drawer open={open} onClose={onClose} title="新建用户">
      <div className={styles.userForm}>
        <Field label="邮箱">
          <TextInput
            type="email"
            value={draft.email}
            disabled={submitting}
            onChange={(event) => onDraftChange({ ...draft, email: event.target.value })}
          />
        </Field>
        <Field label="显示名称">
          <TextInput
            value={draft.displayName}
            disabled={submitting}
            onChange={(event) => onDraftChange({ ...draft, displayName: event.target.value })}
          />
        </Field>
        <Field label="初始密码" hint="至少 8 位，验收演示时可创建临时账号。">
          <TextInput
            type="password"
            value={draft.password}
            disabled={submitting}
            onChange={(event) => onDraftChange({ ...draft, password: event.target.value })}
          />
        </Field>

        <div className={styles.checkSection}>
          <span className={styles.checkTitle}>授权方式</span>
          <div className={styles.segment} role="radiogroup" aria-label="授权方式">
            <button
              type="button"
              role="radio"
              aria-checked={draft.grantMode === "role"}
              className={[
                styles.segmentButton,
                draft.grantMode === "role" && styles.segmentButtonActive,
              ].filter(Boolean).join(" ")}
              disabled={submitting}
              onClick={() => setGrantMode("role")}
            >
              按角色授权
            </button>
            <button
              type="button"
              role="radio"
              aria-checked={draft.grantMode === "custom"}
              className={[
                styles.segmentButton,
                draft.grantMode === "custom" && styles.segmentButtonActive,
              ].filter(Boolean).join(" ")}
              disabled={submitting}
              onClick={() => setGrantMode("custom")}
            >
              自定义权限
            </button>
          </div>
        </div>

        <div className={styles.checkSection}>
          <span className={styles.checkTitle}>角色</span>
          <div className={styles.checkGrid}>
            {roles.map((role) => (
              <label key={role.slug} className={styles.checkItem}>
                <input
                  type="checkbox"
                  checked={draft.roleSlugs.includes(role.slug)}
                  disabled={submitting || draft.grantMode !== "role"}
                  onChange={() => toggleRole(role.slug)}
                />
                <span>{displayRoleName(role)}</span>
              </label>
            ))}
          </div>
        </div>

        <div className={styles.checkSection}>
          <span className={styles.checkTitle}>权限</span>
          <div className={styles.checkGrid}>
            {permissions.map((permission) => (
              <label key={permission.slug} className={styles.checkItem}>
                <input
                  type="checkbox"
                  checked={draft.permissionSlugs.includes(permission.slug)}
                  disabled={submitting || draft.grantMode !== "custom"}
                  onChange={() => togglePermission(permission.slug)}
                />
                <span title={permission.slug}>{displayPermissionName(permission.slug, permission.description)}</span>
              </label>
            ))}
          </div>
        </div>

        <label className={styles.activeToggle}>
          <input
            type="checkbox"
            checked={draft.isActive}
            disabled={submitting}
            onChange={(event) => onDraftChange({ ...draft, isActive: event.target.checked })}
          />
          <span>允许该账号登录</span>
        </label>

        <div className={styles.drawerActions}>
          <Button variant="subtle" onClick={onClose} disabled={submitting}>取消</Button>
          <Button variant="primary" onClick={onSubmit} disabled={!canSubmit} loading={submitting}>创建</Button>
        </div>
      </div>
    </Drawer>
  );
}

// ── Page ─────────────────────────────────────────────────────────
export function SystemPage({ accessToken }: SystemPageProps) {
  const { session } = useAuth();
  const [tab, setTab] = useState<TabKey>("users");
  const [users, setUsers] = useState<SystemUser[]>([]);
  const [roles, setRoles] = useState<SystemRole[]>([]);
  const [permissions, setPermissions] = useState<SystemPermission[]>([]);
  const [auditLogs, setAuditLogs] = useState<SystemAuditLog[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [drawerRoleId, setDrawerRoleId] = useState<number | null>(null);
  const [userDrawerOpen, setUserDrawerOpen] = useState(false);
  const [userDraft, setUserDraft] = useState<UserDraft>({
    displayName: "",
    email: "",
    grantMode: "role",
    isActive: true,
    password: "",
    permissionSlugs: [],
    roleSlugs: [],
  });
  const [isUserSubmitting, setIsUserSubmitting] = useState(false);

  const canViewAuditLogs = session?.permissions.includes("system:view") ?? false;

  const loadSystemData = useCallback(async () => {
    const [u, r, p, a] = await Promise.all([
      listUsers(accessToken),
      listRoles(accessToken),
      listPermissions(accessToken),
      canViewAuditLogs ? listAuditLogs(accessToken) : Promise.resolve([]),
    ]);
    setUsers(u);
    setRoles(r);
    setPermissions(p);
    setAuditLogs(a);
  }, [accessToken, canViewAuditLogs]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      setError(null);
      try {
        if (!cancelled) await loadSystemData();
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "加载失败");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => { cancelled = true; };
  }, [accessToken, loadSystemData]);

  const permissionSlugToDesc = useMemo(() => {
    const m = new Map<string, string>();
    for (const p of permissions) m.set(p.slug, p.description);
    return m;
  }, [permissions]);

  const userById = useMemo(() => {
    const m = new Map<number, SystemUser>();
    for (const u of users) m.set(u.id, u);
    return m;
  }, [users]);

  const roleSlugToName = useMemo(() => {
    const m = new Map<string, string>();
    for (const role of roles) m.set(role.slug, displayRoleName(role));
    return m;
  }, [roles]);

  const activeRole = roles.find((r) => r.id === drawerRoleId) ?? null;

  const auditBars = useMemo(() => {
    const buckets: { label: string; count: number }[] = [];
    const now = new Date();
    now.setMinutes(0, 0, 0);
    for (let i = 23; i >= 0; i -= 1) {
      const d = new Date(now.getTime() - i * 3600_000);
      buckets.push({ label: `${String(d.getHours()).padStart(2, "0")}:00`, count: 0 });
    }
    const startMs = now.getTime() - 23 * 3600_000;
    for (const log of auditLogs) {
      if (!log.created_at) continue;
      const t = new Date(log.created_at).getTime();
      if (Number.isNaN(t)) continue;
      const idx = Math.floor((t - startMs) / 3600_000);
      if (idx >= 0 && idx < 24) buckets[idx].count += 1;
    }
    return buckets;
  }, [auditLogs]);

  const tabDefs: SystemTabDefinition[] = [
    { key: "users", label: "用户", icon: <Users size={14} strokeWidth={2} />, count: users.length },
    { key: "roles", label: "角色", icon: <Shield size={14} strokeWidth={2} />, count: roles.length },
    { key: "permissions", label: "权限", icon: <Key size={14} strokeWidth={2} />, count: permissions.length },
  ];
  if (canViewAuditLogs) {
    tabDefs.push({
      key: "audit",
      label: "审计日志",
      icon: <FileText size={14} strokeWidth={2} />,
      count: auditLogs.length,
    });
  }

  const openUserDrawer = () => {
    setUserDraft({
      displayName: "",
      email: "",
      grantMode: "role",
      isActive: true,
      password: "",
      permissionSlugs: [],
      roleSlugs: roles.some((role) => role.slug === "monitoring_operator")
        ? ["monitoring_operator"]
        : [],
    });
    setUserDrawerOpen(true);
  };

  const handleCreateUser = async () => {
    setIsUserSubmitting(true);
    setError(null);
    try {
      await createUser(accessToken, {
        display_name: userDraft.displayName,
        email: userDraft.email,
        is_active: userDraft.isActive,
        password: userDraft.password,
        permission_slugs: userDraft.grantMode === "custom" ? userDraft.permissionSlugs : [],
        role_slugs: userDraft.grantMode === "role" ? userDraft.roleSlugs : [],
      });
      setUserDrawerOpen(false);
      await loadSystemData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建用户失败");
    } finally {
      setIsUserSubmitting(false);
    }
  };

  return (
    <section className={`page ${styles.page}`}>
      <PageHeader
        eyebrow="权限配置"
        title="系统管理"
        description={canViewAuditLogs ? "用户、角色、权限与审计日志" : "用户、角色与可分配权限"}
        actions={
          tab === "users" ? (
            <Button
              variant="primary"
              size="sm"
              leftIcon={<Plus size={14} strokeWidth={2} />}
              onClick={openUserDrawer}
            >
              新建用户
            </Button>
          ) : null
        }
      />

      {error ? <Alert tone="danger" title="操作失败">{error}</Alert> : null}

      <Tabs variant="line">
        <TabList variant="line" aria-label="系统管理分区">
          {tabDefs.map((t) => (
            <Tab
              key={t.key}
              variant="line"
              active={tab === t.key}
              onSelect={() => setTab(t.key)}
              count={t.count}
              icon={t.icon}
            >
              {t.label}
            </Tab>
          ))}
        </TabList>

        <TabPanel active={tab === "users"}>
          <div className={styles.tabPanel}>
            {loading ? (
              <SkeletonGrid gridClass={styles.userGrid} count={4} height={128} />
            ) : (
              <UsersTab users={users} roleSlugToName={roleSlugToName} />
            )}
          </div>
        </TabPanel>

        <TabPanel active={tab === "roles"}>
          <div className={styles.tabPanel}>
            {loading ? (
              <SkeletonGrid gridClass={styles.roleGrid} count={3} height={180} />
            ) : (
              <RolesTab roles={roles} totalPermissions={permissions.length} onOpen={setDrawerRoleId} />
            )}
          </div>
        </TabPanel>

        <TabPanel active={tab === "permissions"}>
          <div className={styles.tabPanel}>
            {loading ? (
              <SkeletonGrid gridClass={styles.permGrid} count={4} height={200} />
            ) : (
              <PermissionsTab permissions={permissions} />
            )}
          </div>
        </TabPanel>

        <TabPanel active={tab === "audit"}>
          <div className={styles.tabPanel}>
            {loading ? (
              <Skeleton height={280} />
            ) : (
              <AuditTab logs={auditLogs} userById={userById} buckets={auditBars} />
            )}
          </div>
        </TabPanel>
      </Tabs>

      <RoleDrawer
        role={activeRole}
        permissionSlugToDesc={permissionSlugToDesc}
        onClose={() => setDrawerRoleId(null)}
      />
      <UserCreateDrawer
        draft={userDraft}
        onClose={() => setUserDrawerOpen(false)}
        onDraftChange={setUserDraft}
        onSubmit={handleCreateUser}
        open={userDrawerOpen}
        permissions={permissions}
        roles={roles}
        submitting={isUserSubmitting}
      />
    </section>
  );
}
