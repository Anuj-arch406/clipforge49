import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type SocialAccount } from "@/lib/api";
import { Badge, Button, Card, CardTitle, EmptyState, Input, Select } from "@/components/ui";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const errText = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");

export function AccountsPage() {
  const [accounts, setAccounts] = useState<SocialAccount[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setAccounts(await api.listAccounts());
      setLoadError(null);
    } catch (e) {
      setLoadError(errText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="space-y-5 max-w-3xl">
      <div>
        <h1 className="text-xl font-semibold">Accounts</h1>
        <p className="text-sm text-text-secondary mt-1">
          Connect YouTube and Instagram to post your clips. Keys and tokens stay on this PC.
        </p>
      </div>

      {loadError && (
        <Card className="border-primary/40">
          <p className="text-primary">{loadError}</p>
          <Button className="mt-3" size="sm" onClick={load}>
            Retry
          </Button>
        </Card>
      )}

      <YouTubeCard onConnected={load} />
      <InstagramCard onConnected={load} />

      <Card>
        <CardTitle>Connected accounts</CardTitle>
        {accounts.length === 0 ? (
          <EmptyState title="Nothing connected yet" description="Connect an account above." />
        ) : (
          <ul className="space-y-2">
            {accounts.map((a) => (
              <li key={a.id} className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  <Badge tone={a.platform === "youtube" ? "primary" : "secondary"}>
                    {a.platform === "youtube" ? "YouTube" : "Instagram"}
                  </Badge>
                  <span>{a.display_name}</span>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={async () => {
                    await api.deleteAccount(a.id);
                    void load();
                  }}
                >
                  Disconnect
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

function YouTubeCard({ onConnected }: { onConnected: () => void }) {
  const [clientId, setClientId] = useState("");
  const [secret, setSecret] = useState("");
  const [configured, setConfigured] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .getYoutubeConfig()
      .then((c) => {
        setConfigured(c.configured);
        if (c.client_id) setClientId(c.client_id);
      })
      .catch(() => undefined);
  }, []);

  async function save() {
    setErr(null);
    try {
      await api.saveYoutubeConfig({ client_id: clientId.trim(), client_secret: secret.trim() });
      setConfigured(true);
      setSecret("");
      setMsg("Keys saved.");
    } catch (e) {
      setErr(errText(e));
    }
  }

  async function connect() {
    setBusy(true);
    setErr(null);
    setMsg("Your browser opened. Sign in with Google and allow access…");
    try {
      const before = (await api.listAccounts()).length;
      await api.connectYoutube();
      for (let i = 0; i < 60; i++) {
        await sleep(2000);
        if ((await api.listAccounts()).length > before) {
          setMsg("YouTube connected!");
          onConnected();
          return;
        }
      }
      setMsg(null);
      setErr("Timed out waiting for sign-in. Try again.");
    } catch (e) {
      setMsg(null);
      setErr(e instanceof ApiError ? e.message : errText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardTitle>YouTube</CardTitle>
      <ol className="text-sm text-text-secondary list-decimal pl-5 space-y-1 mb-3">
        <li>Go to console.cloud.google.com and create a project.</li>
        <li>Enable “YouTube Data API v3”.</li>
        <li>Set up the OAuth consent screen and add yourself as a test user.</li>
        <li>Create credentials: OAuth client ID, type “Desktop app”.</li>
        <li>Paste the client ID and secret below, then connect.</li>
      </ol>
      <div className="grid sm:grid-cols-2 gap-3">
        <Input label="Client ID" value={clientId} onChange={(e) => setClientId(e.target.value)} />
        <Input
          label="Client secret"
          type="password"
          value={secret}
          onChange={(e) => setSecret(e.target.value)}
          placeholder={configured ? "(saved)" : ""}
        />
      </div>
      <div className="flex gap-2 mt-3">
        <Button variant="secondary" disabled={!clientId.trim() || !secret.trim()} onClick={save}>
          Save keys
        </Button>
        <Button disabled={!configured || busy} onClick={connect}>
          {busy ? "Waiting for sign-in…" : "Connect YouTube"}
        </Button>
      </div>
      {msg && <p className="text-sm mt-2">{msg}</p>}
      {err && (
        <p className="text-sm text-primary mt-2" role="alert">
          {err}
        </p>
      )}
    </Card>
  );
}

function InstagramCard({ onConnected }: { onConnected: () => void }) {
  const [userId, setUserId] = useState("");
  const [token, setToken] = useState("");
  const [host, setHost] = useState("facebook");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function connect() {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const r = await api.connectInstagram({
        ig_user_id: userId.trim(),
        access_token: token.trim(),
        host,
      });
      setMsg(`Connected @${r.display_name}`);
      setToken("");
      onConnected();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardTitle>Instagram (Reels)</CardTitle>
      <ol className="text-sm text-text-secondary list-decimal pl-5 space-y-1 mb-3">
        <li>You need an Instagram Business or Creator account.</li>
        <li>Create an app at developers.facebook.com and add Instagram API access.</li>
        <li>Add your own account as a tester and generate a long-lived access token.</li>
        <li>Paste your Instagram user ID and the token below.</li>
      </ol>
      <div className="grid sm:grid-cols-2 gap-3">
        <Input label="Instagram user ID" value={userId} onChange={(e) => setUserId(e.target.value)} />
        <Input
          label="Access token"
          type="password"
          value={token}
          onChange={(e) => setToken(e.target.value)}
        />
        <Select
          label="Token type"
          value={host}
          onChange={(e) => setHost(e.target.value)}
          options={[
            { value: "facebook", label: "Facebook Login token" },
            { value: "instagram", label: "Instagram Login token" },
          ]}
        />
      </div>
      <Button className="mt-3" disabled={busy || !userId.trim() || !token.trim()} onClick={connect}>
        {busy ? "Checking…" : "Connect Instagram"}
      </Button>
      {msg && <p className="text-sm mt-2">{msg}</p>}
      {err && (
        <p className="text-sm text-primary mt-2" role="alert">
          {err}
        </p>
      )}
    </Card>
  );
}
