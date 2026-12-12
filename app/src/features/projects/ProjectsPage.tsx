import { FormEvent, useCallback, useEffect, useState } from "react";
import { ImportPanel } from "./ImportPanel";
import {
  api,
  ApiError,
  type ContentProfile,
  type Project,
} from "@/lib/api";
import {
  Button,
  Card,
  CardTitle,
  EmptyState,
  Input,
  Select,
  Badge,
  Dialog,
} from "@/components/ui";

type LoadState =
  | { status: "loading" }
  | { status: "ok"; projects: Project[]; profiles: ContentProfile[] }
  | { status: "error"; message: string };

export function ProjectsPage() {
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const [title, setTitle] = useState("");
  const [openImport, setOpenImport] = useState<string | null>(null);
  const [profileId, setProfileId] = useState("profile-general");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<Project | null>(null);

  const load = useCallback(() => {
    setState({ status: "loading" });
    Promise.all([api.listProjects("active"), api.listProfiles()])
      .then(([projects, profiles]) => {
        setState({ status: "ok", projects, profiles });
        if (profiles.length && !profiles.find((p) => p.id === profileId)) {
          setProfileId(profiles[0].id);
        }
      })
      .catch((err) => {
        setState({
          status: "error",
          message: err instanceof ApiError ? err.message : "Failed to load projects",
        });
      });
  }, [profileId]);

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    if (!title.trim()) return;
    setCreating(true);
    setCreateError(null);
    try {
      await api.createProject({ title: title.trim(), profile_id: profileId });
      setTitle("");
      load();
    } catch (err) {
      setCreateError(err instanceof ApiError ? err.message : "Create failed");
    } finally {
      setCreating(false);
    }
  }

  async function onDelete(project: Project) {
    try {
      await api.deleteProject(project.id);
      setConfirmDelete(null);
      load();
    } catch (err) {
      setCreateError(err instanceof ApiError ? err.message : "Delete failed");
      setConfirmDelete(null);
    }
  }

  function profileName(id: string | null, profiles: ContentProfile[]): string {
    if (!id) return "—";
    return profiles.find((p) => p.id === id)?.name ?? id;
  }

  return (
    <div className="space-y-5 max-w-4xl">
      <div>
        <h1 className="text-xl font-semibold">Projects</h1>
        <p className="text-sm text-text-secondary mt-1">
          Local library. Source videos stay on your machine.
        </p>
      </div>

      {state.status === "error" && (
        <Card className="border-primary/40">
          <p className="font-medium text-primary">Could not load projects</p>
          <p className="text-sm text-text-secondary mt-1">{state.message}</p>
          <Button className="mt-3" size="sm" onClick={load}>
            Retry
          </Button>
        </Card>
      )}

      <Card>
        <CardTitle>New project</CardTitle>
        <form onSubmit={onCreate} className="flex flex-col sm:flex-row gap-3 items-end">
          <div className="flex-1 w-full">
            <Input
              label="Title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Podcast Episode 12"
              required
            />
          </div>
          {state.status === "ok" && (
            <div className="w-full sm:w-48">
              <Select
                label="Content profile"
                value={profileId}
                onChange={(e) => setProfileId(e.target.value)}
                options={state.profiles.map((p) => ({
                  value: p.id,
                  label: p.name,
                }))}
              />
            </div>
          )}
          <Button type="submit" disabled={creating || !title.trim()}>
            {creating ? "Creating…" : "Create"}
          </Button>
        </form>
        {createError && (
          <p className="text-sm text-primary mt-2" role="alert">
            {createError}
          </p>
        )}
      </Card>

      {state.status === "loading" && (
        <p className="text-sm text-text-secondary">Loading projects…</p>
      )}

      {state.status === "ok" && state.projects.length === 0 && (
        <EmptyState
          title="No projects yet"
          description="Create a project, then use “Add video” to import a file or a YouTube link."
        />
      )}

      {state.status === "ok" && state.projects.length > 0 && (
        <ul className="space-y-2">
          {state.projects.map((p) => (
            <li key={p.id}>
              <Card>
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div>
                  <div className="font-medium text-text">{p.title}</div>
                  <div className="text-xs text-text-secondary mt-1 flex flex-wrap gap-2 items-center">
                    <Badge tone="neutral">
                      {profileName(p.profile_id, state.profiles)}
                    </Badge>
                    <span>
                      Updated {new Date(p.updated_at).toLocaleString()}
                    </span>
                  </div>
                </div>
                <div className="flex gap-2">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() =>
                      setOpenImport(openImport === p.id ? null : p.id)
                    }
                  >
                    {openImport === p.id ? "Close" : "Add video"}
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setConfirmDelete(p)}
                  >
                    Delete
                  </Button>
                </div>
              </div>
              {openImport === p.id && <ImportPanel projectId={p.id} />}
              </Card>
            </li>
          ))}
        </ul>
      )}

      <Dialog
        open={!!confirmDelete}
        onClose={() => setConfirmDelete(null)}
        title="Delete project?"
      >
        <p className="text-sm text-text-secondary mb-4">
          “{confirmDelete?.title}” will be removed from the library. This does
          not delete source video files on disk.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setConfirmDelete(null)}>
            Cancel
          </Button>
          <Button
            variant="danger"
            onClick={() => confirmDelete && onDelete(confirmDelete)}
          >
            Delete
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
