/**
 * Fork: find a series group's collected editions on ComicVine and add the
 * chosen ones in one go, each going into the group folder once it is added.
 * Only editions named "<group>: …" from a publisher the group already has, and
 * not in the library yet, start ticked.
 */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useToast } from "@/components/ui/toast";
import {
  useAddGroupEditions,
  useGroupEditionsSearch,
  type GroupEdition,
  type GroupEditionStatus,
} from "@/hooks/useSeriesPlacement";
import { ApiError } from "@/lib/api";

const STATUS_LABEL: Record<GroupEditionStatus, string> = {
  suggested: "",
  other_publisher: "other publisher",
  in_library: "in the library",
  other_name: "not named after the group",
  same_name: "same name as the group",
};

const SELECTABLE: GroupEditionStatus[] = ["suggested", "other_publisher"];

// About three ComicVine requests per added series; ComicVine allows about
// 200 an hour for each kind of request.
const MANY = 30;

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.userMessage : fallback;
}

function underRoot(folder: string | null, from: string | null, to: string) {
  if (!folder || !from || from === to || !folder.startsWith(`${from}/`)) {
    return folder;
  }
  return `${to}${folder.slice(from.length)}`;
}

interface AddGroupEditionsDialogProps {
  comicId: string;
  group: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function AddGroupEditionsDialog({
  comicId,
  group,
  open,
  onOpenChange,
}: AddGroupEditionsDialogProps) {
  const search = useGroupEditionsSearch(comicId, open);
  const add = useAddGroupEditions();
  const { addToast } = useToast();
  // null until the operator changes something: then the suggestions stand.
  const [picked, setPicked] = useState<string[] | null>(null);
  const [root, setRoot] = useState<string | null>(null);
  const [kind, setKind] = useState<"comic" | "manga" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const data = search.data;
  const results = data?.results ?? [];
  const selected =
    picked ??
    results.filter((r) => r.status === "suggested").map((r) => r.comic_id);
  const chosenRoot = root ?? data?.root ?? null;
  const contentType = kind ?? data?.content_type ?? "comic";

  const close = (next: boolean) => {
    if (add.isPending) return;
    if (!next) {
      setPicked(null);
      setRoot(null);
      setKind(null);
      setError(null);
    }
    onOpenChange(next);
  };

  const toggle = (edition: GroupEdition) =>
    setPicked(
      selected.includes(edition.comic_id)
        ? selected.filter((id) => id !== edition.comic_id)
        : [...selected, edition.comic_id],
    );

  const submit = async () => {
    setError(null);
    try {
      const result = await add.mutateAsync({
        comicId,
        comicIds: selected,
        root: chosenRoot,
        contentType,
      });
      close(false);
      addToast({
        type: result.failed.length ? "error" : "success",
        title: `${result.queued.length} series queued`,
        description: [
          "They are added one at a time and moved into the group folder.",
          ...result.failed.map((f) => `${f.comic_id}: ${f.reason}`),
        ].join(" "),
        duration: 8000,
      });
    } catch (submitError) {
      setError(errorText(submitError, "Comicarr could not queue the series."));
    }
  };

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Add collected editions of {group}</DialogTitle>
          <DialogDescription>
            ComicVine series named "{group}: …". Editions from a publisher the
            group already has, and not in the library yet, start ticked. Each
            one is added and then moved into the group folder.
          </DialogDescription>
        </DialogHeader>

        {search.isLoading ? (
          <p className="text-sm text-muted-foreground">Searching ComicVine…</p>
        ) : search.isError ? (
          <p role="alert" className="text-sm text-[var(--status-error)]">
            {errorText(search.error, "The ComicVine search failed.")}
          </p>
        ) : (
          <form
            className="grid gap-4"
            onSubmit={(event) => {
              event.preventDefault();
              void submit();
            }}
          >
            {data && data.roots.length > 1 ? (
              <label className="grid gap-1.5 text-sm">
                <span className="font-medium">Library root</span>
                <select
                  className="h-9 rounded-control border border-border-subtle bg-surface-1 px-2 text-sm"
                  value={chosenRoot ?? ""}
                  onChange={(event) => setRoot(event.target.value)}
                >
                  {data.roots.map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}

            <fieldset className="grid gap-1.5 text-sm">
              <legend className="mb-1 font-medium">Catalog them as</legend>
              <div className="flex gap-4">
                {(["comic", "manga"] as const).map((option) => (
                  <label key={option} className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="group-editions-kind"
                      className="accent-primary"
                      checked={contentType === option}
                      onChange={() => setKind(option)}
                    />
                    {option === "comic" ? "Comic" : "Manga"}
                  </label>
                ))}
              </div>
              <span className="text-xs text-muted-foreground">
                Like this series. Metadata still comes from ComicVine; manga use
                the manga file format and volume numbering.
              </span>
            </fieldset>

            {results.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                ComicVine has no series named after {group}.
              </p>
            ) : (
              <ul className="grid max-h-[50vh] gap-2 overflow-y-auto">
                {results.map((edition) => {
                  const selectable = SELECTABLE.includes(edition.status);
                  const folder = underRoot(
                    edition.folder,
                    data?.root ?? null,
                    chosenRoot ?? "",
                  );
                  return (
                    <li key={edition.comic_id}>
                      <label className="flex items-start gap-2 text-sm">
                        <input
                          type="checkbox"
                          className="mt-1 accent-primary"
                          checked={selected.includes(edition.comic_id)}
                          disabled={!selectable}
                          onChange={() => toggle(edition)}
                        />
                        <span className="min-w-0">
                          <span className="font-medium">{edition.name}</span>
                          <span className="text-muted-foreground">
                            {edition.year ? ` (${edition.year})` : ""}
                            {edition.publisher ? ` · ${edition.publisher}` : ""}
                          </span>
                          {STATUS_LABEL[edition.status] ? (
                            <span className="mono-label ms-2">
                              {STATUS_LABEL[edition.status]}
                            </span>
                          ) : null}
                          {selectable && folder ? (
                            <span className="mono-meta block break-all">
                              {folder}
                            </span>
                          ) : null}
                        </span>
                      </label>
                    </li>
                  );
                })}
              </ul>
            )}

            {selected.length > MANY ? (
              <p className="text-xs text-muted-foreground">
                Each series takes a few ComicVine requests, and ComicVine allows
                about 200 an hour. {selected.length} series are added slowly,
                one at a time.
              </p>
            ) : null}

            {error ? (
              <p role="alert" className="text-sm text-[var(--status-error)]">
                {error}
              </p>
            ) : null}

            <DialogFooter className="gap-2">
              <Button
                type="button"
                variant="outline"
                disabled={add.isPending}
                onClick={() => close(false)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={add.isPending || selected.length === 0}
                aria-busy={add.isPending}
              >
                {add.isPending ? "Queueing…" : `Add ${selected.length} series`}
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
