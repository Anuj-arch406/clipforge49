import { useCallback, useEffect, useState } from "react";
import {
  api,
  type ReadyExport,
  type ScheduledPost,
  type SocialAccount,
} from "@/lib/api";
import { Badge, Button, Card, CardTitle, EmptyState, Input, Select } from "@/components/ui";

const errText = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");

function localInputValue(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

const TONE: Record<string, "neutral" | "primary" | "success" | "warning"> = {
  pending: "warning",
  publishing: "warning",
  published: "success",
  failed: "primary",
  cancelled: "neutral",
};

export function CalendarPage() {
  const [exportsList, setExports] = useState<ReadyExport[]>([]);
  const [accounts, setAccounts] = useState<SocialAccount[]>([]);
  const [posts, setPosts] = useState<ScheduledPost[]>([]);
  const [exportId, setExportId] = useState("");
  const [accountId, setAccountId] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [privacy, setPrivacy] = useState("public");
  const [native, setNative] = useState(true);
  const [when, setWhen] = useState(localInputValue(new Date(Date.now() + 3600_000)));
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [e, a, p] = await Promise.all([
        api.listReadyExports(),
        api.listAccounts(),
        api.listPosts(),
      ]);
      setExports(e);
      setAccounts(a);
      setPosts(p);
      setExportId((cur) => cur || e[0]?.id || "");
      setAccountId((cur) => cur || a[0]?.id || "");
    } catch (ex) {
      setErr(errText(ex));
    }
  }, []);

  useEffect(() => {
    void load();
    const t = setInterval(() => void load(), 10000);
    return () => clearInterval(t);
  }, [load]);

  const selectedAccount = accounts.find((a) => a.id === accountId);

  async function submit(now: boolean) {
    setBusy(true);
    setErr(null);
    try {
      const at = now ? new Date() : new Date(when);
      if (Number.isNaN(at.getTime())) throw new Error("Pick a valid date and time");
      const r = await api.createPost({
        export_id: exportId,
        account_id: accountId,
        title: title.trim(),
        description,
        privacy,
        scheduled_at: at.toISOString(),
        native_schedule:
          !now && native && selectedAccount?.platform === "youtube" && at.getTime() > Date.now(),
      });
      if (now) await api.publishNow(r.id);
      setTitle("");
      setDescription("");
      await load();
    } catch (ex) {
      setErr(errText(ex));
    } finally {
      setBusy(false);
    }
  }

  const exportLabel = (x: ReadyExport) =>
    `${x.project_title} · ${x.aspect_ratio} · ${Math.round((x.end_ms - x.start_ms) / 1000)}s`;

  const canPost = exportsList.length > 0 && accounts.length > 0;

  return (
    <div className="space-y-5 max-w-3xl">
      <div>
        <h1 className="text-xl font-semibold">Calendar</h1>
        <p className="text-sm text-text-secondary mt-1">
          Schedule exported clips. CLIPFORGE must be open on this PC at post time. If it was
          closed, the post goes out when you next open it.
        </p>
      </div>

      {err && (
        <p className="text-sm text-primary" role="alert">
          {err}
        </p>
      )}

      <Card>
        <CardTitle>New post</CardTitle>
        {!canPost ? (
          <EmptyState
            title="Nothing to post yet"
            description={
              accounts.length === 0
                ? "Connect an account on the Accounts page first."
                : "Export a clip first. Only finished exports can be posted."
            }
          />
        ) : (
          <div className="space-y-3">
            <div className="grid sm:grid-cols-2 gap-3">
              <Select
                label="Clip"
                value={exportId}
                onChange={(e) => setExportId(e.target.value)}
                options={exportsList.map((x) => ({ value: x.id, label: exportLabel(x) }))}
              />
              <Select
                label="Account"
                value={accountId}
                onChange={(e) => setAccountId(e.target.value)}
                options={accounts.map((a) => ({
                  value: a.id,
                  label: `${a.platform === "youtube" ? "YouTube" : "Instagram"} · ${a.display_name}`,
                }))}
              />
            </div>
            <Input label="Title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={100} />
            <Input
              label="Description / caption"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
            <div className="grid sm:grid-cols-2 gap-3">
              <Input
                label="Post at"
                type="datetime-local"
                value={when}
                onChange={(e) => setWhen(e.target.value)}
              />
              {selectedAccount?.platform === "youtube" && (
                <Select
                  label="Visibility"
                  value={privacy}
                  onChange={(e) => setPrivacy(e.target.value)}
                  options={[
                    { value: "public", label: "Public" },
                    { value: "unlisted", label: "Unlisted" },
                    { value: "private", label: "Private" },
                  ]}
                />
              )}
            </div>
            {selectedAccount?.platform === "youtube" ? (
              <label className="flex items-start gap-2 text-sm text-text-secondary">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={native}
                  onChange={(e) => setNative(e.target.checked)}
                />
                <span>
                  Let YouTube publish it at that time. The video uploads now and goes public on
                  schedule, even if this PC is off. The time must be at least 10 minutes ahead.
                  Change or delete it later in YouTube Studio.
                </span>
              </label>
            ) : (
              <p className="text-xs text-text-secondary">
                Instagram can&apos;t schedule by itself. CLIPFORGE posts at the chosen time, so
                keep it open on this PC.
              </p>
            )}
            <div className="flex gap-2">
              <Button disabled={busy || !title.trim()} onClick={() => submit(false)}>
                Schedule
              </Button>
              <Button variant="secondary" disabled={busy || !title.trim()} onClick={() => submit(true)}>
                Post now
              </Button>
            </div>
          </div>
        )}
      </Card>

      <Card>
        <CardTitle>Scheduled and past posts</CardTitle>
        {posts.length === 0 ? (
          <EmptyState title="No posts yet" />
        ) : (
          <ul className="space-y-3">
            {posts.map((p) => (
              <li key={p.id} className="flex flex-col gap-1 border-b border-elevated/50 pb-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 flex-wrap">
                    <Badge tone={TONE[p.status] ?? "neutral"}>
                      {p.native_schedule && p.status === "published" && new Date(p.scheduled_at) > new Date()
                        ? "scheduled on YouTube"
                        : p.status}
                    </Badge>
                    <span className="font-medium">{p.title}</span>
                    <span className="text-xs text-text-secondary">
                      {p.platform} · {p.account_name ?? "removed account"}
                    </span>
                  </div>
                  <div className="flex gap-2">
                    {(p.status === "pending" || p.status === "failed") && (
                      <>
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={async () => {
                            await api.publishNow(p.id).catch((e) => setErr(errText(e)));
                            void load();
                          }}
                        >
                          {p.status === "failed" ? "Retry" : "Post now"}
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={async () => {
                            await api.cancelPost(p.id).catch((e) => setErr(errText(e)));
                            void load();
                          }}
                        >
                          Cancel
                        </Button>
                      </>
                    )}
                  </div>
                </div>
                <div className="text-xs text-text-secondary">
                  {new Date(p.scheduled_at).toLocaleString()}
                  {p.result_url && (
                    <>
                      {" · "}
                      <a className="text-primary underline" href={p.result_url} target="_blank" rel="noreferrer">
                        View post
                      </a>
                    </>
                  )}
                </div>
                {p.last_error && <div className="text-xs text-primary">{p.last_error}</div>}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
