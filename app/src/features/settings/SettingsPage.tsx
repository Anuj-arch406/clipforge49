import { FormEvent, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { Button, Card, CardTitle, Input, Select } from "@/components/ui";

type Prefs = {
  dataDirHint: string;
  defaultProfileId: string;
};

const DEFAULTS: Prefs = {
  dataDirHint: "",
  defaultProfileId: "profile-general",
};

export function SettingsPage() {
  const [prefs, setPrefs] = useState<Prefs>(DEFAULTS);
  const [profiles, setProfiles] = useState<Array<{ id: string; name: string }>>([]);
  const [status, setStatus] = useState<"loading" | "ready" | "saving" | "error" | "saved">(
    "loading",
  );
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [settings, profileList] = await Promise.all([
          api.getSettings().catch(() => ({})),
          api.listProfiles(),
        ]);
        if (cancelled) return;
        const stored = ((settings as Record<string, unknown>)["user.prefs"] as Partial<Prefs> | undefined) ?? {};
        setPrefs({ ...DEFAULTS, ...stored });
        setProfiles(profileList.map((p) => ({ id: p.id, name: p.name })));
        setStatus("ready");
      } catch (err) {
        if (!cancelled) {
          setStatus("error");
          setMessage(err instanceof ApiError ? err.message : "Failed to load settings");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  async function onSave(e: FormEvent) {
    e.preventDefault();
    setStatus("saving");
    setMessage(null);
    try {
      await api.putSetting("user.prefs", prefs);
      setStatus("saved");
      setMessage("Settings saved locally.");
    } catch (err) {
      setStatus("error");
      setMessage(err instanceof ApiError ? err.message : "Save failed");
    }
  }

  return (
    <div className="space-y-5 max-w-xl">
      <div>
        <h1 className="text-xl font-semibold">Settings</h1>
        <p className="text-sm text-text-secondary mt-1">
          Preferences are stored in the local SQLite database.
        </p>
      </div>

      {status === "loading" && (
        <p className="text-sm text-text-secondary">Loading settings…</p>
      )}

      {status === "error" && message && (
        <Card className="border-primary/40">
          <p className="text-sm text-primary">{message}</p>
        </Card>
      )}

      {(status === "ready" || status === "saving" || status === "saved" || status === "error") && (
        <Card>
          <CardTitle>Preferences</CardTitle>
          <form onSubmit={onSave} className="space-y-4">
            <Input
              label="Data directory hint (display only)"
              value={prefs.dataDirHint}
              onChange={(e) =>
                setPrefs((p) => ({ ...p, dataDirHint: e.target.value }))
              }
              placeholder="e.g. D:\\ClipForge"
            />
            <Select
              label="Default content profile"
              value={prefs.defaultProfileId}
              onChange={(e) =>
                setPrefs((p) => ({ ...p, defaultProfileId: e.target.value }))
              }
              options={
                profiles.length
                  ? profiles.map((p) => ({ value: p.id, label: p.name }))
                  : [{ value: "profile-general", label: "General" }]
              }
            />
            <div className="flex items-center gap-3">
              <Button type="submit" disabled={status === "saving"}>
                {status === "saving" ? "Saving…" : "Save"}
              </Button>
              {status === "saved" && message && (
                <span className="text-sm text-emerald-400">{message}</span>
              )}
            </div>
          </form>
        </Card>
      )}
    </div>
  );
}
