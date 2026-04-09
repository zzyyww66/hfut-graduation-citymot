import { useEffect, useState } from "react";
import {
  listUsers,
  listRoles,
  listPermissions,
  listAuditLogs,
} from "../system/systemApi";
import type {
  SystemUser,
  SystemRole,
  SystemPermission,
  SystemAuditLog,
} from "../system/systemApi";

type SystemPageProps = {
  accessToken: string;
};

type TabKey = "users" | "roles" | "permissions" | "audit";

function formatDate(iso: string | null) {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

export function SystemPage({ accessToken }: SystemPageProps) {
  const [tab, setTab] = useState<TabKey>("users");
  const [users, setUsers] = useState<SystemUser[]>([]);
  const [roles, setRoles] = useState<SystemRole[]>([]);
  const [permissions, setPermissions] = useState<SystemPermission[]>([]);
  const [auditLogs, setAuditLogs] = useState<SystemAuditLog[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const [u, r, p, a] = await Promise.all([
          listUsers(accessToken),
          listRoles(accessToken),
          listPermissions(accessToken),
          listAuditLogs(accessToken),
        ]);
        if (!cancelled) {
          setUsers(u);
          setRoles(r);
          setPermissions(p);
          setAuditLogs(a);
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "加载失败");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => { cancelled = true; };
  }, [accessToken]);

  const tabs: { key: TabKey; label: string; count: number }[] = [
    { key: "users", label: "用户", count: users.length },
    { key: "roles", label: "角色", count: roles.length },
    { key: "permissions", label: "权限", count: permissions.length },
    { key: "audit", label: "审计日志", count: auditLogs.length },
  ];

  return (
    <section className="page system-page">
      <div className="system-header">
        <h2 className="system-header__title">系统管理</h2>
      </div>

      {error && <p className="system-error">{error}</p>}

      <div className="system-tabs">
        {tabs.map((t) => (
          <button
            key={t.key}
            type="button"
            className={`system-tab ${tab === t.key ? "system-tab--active" : ""}`}
            onClick={() => setTab(t.key)}
          >
            {t.label}
            <span className="system-tab__count">{t.count}</span>
          </button>
        ))}
      </div>

      {loading ? (
        <p className="system-loading">加载中...</p>
      ) : (
        <div className="system-content">
          {tab === "users" && (
            <table className="system-table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>邮箱</th>
                  <th>姓名</th>
                  <th>角色</th>
                  <th>状态</th>
                  <th>创建时间</th>
                </tr>
              </thead>
              <tbody>
                {users.map((u) => (
                  <tr key={u.id}>
                    <td className="system-table__mono">{u.id}</td>
                    <td>{u.email}</td>
                    <td>{u.display_name}</td>
                    <td>
                      <div className="system-badges">
                        {u.roles.map((r) => (
                          <span key={r} className="system-badge">{r}</span>
                        ))}
                      </div>
                    </td>
                    <td>{u.is_active ? "是" : "否"}</td>
                    <td className="system-table__mono">{formatDate(u.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          {tab === "roles" && (
            <div className="system-roles">
              {roles.map((r) => (
                <div key={r.id} className="system-role-card">
                  <div className="system-role-card__header">
                    <h4 className="system-role-card__name">{r.name}</h4>
                    <span className="system-badge">{r.slug}</span>
                  </div>
                  <p className="system-role-card__desc">{r.description}</p>
                  <div className="system-role-card__perms">
                    {r.permissions.map((p) => (
                      <code key={p} className="system-perm-chip">{p}</code>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}

          {tab === "permissions" && (
            <table className="system-table">
              <thead>
                <tr>
                  <th>标识符</th>
                  <th>描述</th>
                </tr>
              </thead>
              <tbody>
                {permissions.map((p) => (
                  <tr key={p.id}>
                    <td><code className="system-table__code">{p.slug}</code></td>
                    <td>{p.description}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          {tab === "audit" && (
            <>
              {auditLogs.length === 0 ? (
                <p className="system-empty">暂无审计日志。</p>
              ) : (
                <table className="system-table">
                  <thead>
                    <tr>
                      <th>时间</th>
                      <th>操作者</th>
                      <th>操作</th>
                      <th>资源</th>
                    </tr>
                  </thead>
                  <tbody>
                    {auditLogs.map((log) => (
                      <tr key={log.id}>
                        <td className="system-table__mono">{formatDate(log.created_at)}</td>
                        <td>{log.actor_user_id ?? "system"}</td>
                        <td>{log.action}</td>
                        <td>{log.resource_type}{log.resource_id ? ` #${log.resource_id}` : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </>
          )}
        </div>
      )}
    </section>
  );
}
