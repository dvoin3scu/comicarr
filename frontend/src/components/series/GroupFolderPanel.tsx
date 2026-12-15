/**
 * Fork: the group folder of this series' group. ComicVine lists each trade
 * paperback of a story as its own series; the group folder keeps them side by
 * side in one folder (each still in its own subfolder). Shows where every
 * member is and would go, moves the chosen ones, and sets the folder's year.
 */
import { useState } from "react";
import { CalendarDays, FolderInput, LibraryBig } from "lucide-react";
import { AddGroupEditionsDialog } from "@/components/series/AddGroupEditionsDialog";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/components/ui/toast";
import {
  useGroupFolder,
  useMoveToGroupFolder,
  useSetGroupYear,
  type GroupFolderPlan,
} from "@/hooks/useSeriesPlacement";
import { ApiError } from "@/lib/api";

const YEAR_SOURCE: Record<string, string> = {
  saved: "saved",
  series: "from the group's series",
  members: "from its oldest member",
};

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.userMessage : fallback;
}

function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`;
}

export function GroupFolderPanel({ comicId }: { comicId: string }) {
  const view = useGroupFolder(comicId);
  const move = useMoveToGroupFolder();
  const setYear = useSetGroupYear();
  const { addToast } = useToast();

  const [moveOpen, setMoveOpen] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [confirm, setConfirm] = useState(false);
  const [moveError, setMoveError] = useState<string | null>(null);

  const [yearOpen, setYearOpen] = useState(false);
  const [year, setYearText] = useState("");
  const [groupType, setGroupType] = useState("");
  const [yearError, setYearError] = useState<string | null>(null);
  const [editionsOpen, setEditionsOpen] = useState(false);

  const data = view.data;
  if (view.isError || !data || !data.enabled || data.manga) return null;
  const searchGroup = data.search_group ?? data.group;
  if (!searchGroup) return null;

  const editions = (
    <AddGroupEditionsDialog
      comicId={comicId}
      group={searchGroup}
      open={editionsOpen}
      onOpenChange={setEditionsOpen}
    />
  );
  const editionsButton = (
    <Button variant="outline" size="sm" onClick={() => setEditionsOpen(true)}>
      <LibraryBig aria-hidden="true" />
      Add collected editions…
    </Button>
  );

  if (!data.group || data.members.length === 0) {
    return (
      <section
        className="rounded-lg border border-border-subtle bg-surface-1 px-4 py-3"
        aria-labelledby="group-folder-title"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <span id="group-folder-title" className="text-[13px] font-semibold">
              Group folder
            </span>
            <p className="mt-1 text-xs text-muted-foreground">
              No collected editions of {searchGroup} in the library yet. Find
              them on ComicVine and add them into one group folder.
            </p>
          </div>
          <div className="flex shrink-0 flex-wrap justify-end gap-2">
            {editionsButton}
          </div>
        </div>
        {editions}
      </section>
    );
  }

  const members = data.members;
  const inPlace = members.filter((m) => m.status === "in_place").length;
  const movable = members.filter((m) => m.status === "move");
  const chosen = members.filter((m) => selected.includes(m.comic_id));
  const needsConfirm = chosen.some((m) => m.needs_confirmation);

  const openMove = () => {
    setMoveError(null);
    setConfirm(false);
    setSelected(movable.map((m) => m.comic_id));
    setMoveOpen(true);
  };

  const toggle = (member: GroupFolderPlan) =>
    setSelected((current) =>
      current.includes(member.comic_id)
        ? current.filter((id) => id !== member.comic_id)
        : [...current, member.comic_id],
    );

  const runMove = async () => {
    setMoveError(null);
    try {
      const result = await move.mutateAsync({
        comicId,
        comicIds: selected,
        confirm,
      });
      setMoveOpen(false);
      const failed = result.results.filter((r) => r.status === "error");
      addToast({
        type: failed.length ? "error" : "success",
        title: failed.length
          ? "Some series did not move"
          : "Moved to the group folder",
        description: [
          `${plural(result.moved, "series", "series")} moved.`,
          ...failed.map((r) => `${r.name ?? r.comic_id}: ${r.reason ?? ""}`),
        ].join(" "),
      });
    } catch (error) {
      setMoveError(errorText(error, "Comicarr could not move the series."));
    }
  };

  const openYear = () => {
    setYearError(null);
    setYearText(data.group_year ?? "");
    setGroupType(data.group_type ?? "");
    setYearOpen(true);
  };

  const saveYear = async (value: string | null) => {
    setYearError(null);
    try {
      await setYear.mutateAsync({
        group: data.group as string,
        year: value,
        type: value === null ? null : groupType.trim() || null,
      });
      setYearOpen(false);
      addToast({
        type: "success",
        title: "Group folder saved",
        description:
          "Series already in a group folder move only when you move them again.",
      });
    } catch (error) {
      setYearError(errorText(error, "Comicarr could not save the year."));
    }
  };

  return (
    <section
      className="rounded-lg border border-border-subtle bg-surface-1 px-4 py-3"
      aria-labelledby="group-folder-title"
    >
      <div className="grid gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span id="group-folder-title" className="text-[13px] font-semibold">
              Group folder
            </span>
            <span className="mono-label">
              {inPlace} of {members.length} in place
            </span>
          </div>
          <p className="mono-meta mt-1 break-all" data-testid="group-folder">
            {data.container ?? "…"}
          </p>
          <p className="mt-1 text-xs text-muted-foreground">
            Year {data.group_year ?? "unknown"}
            {data.group_year_source
              ? ` (${YEAR_SOURCE[data.group_year_source] ?? data.group_year_source})`
              : ""}
            {data.group_type ? ` · Type ${data.group_type}` : ""}
          </p>
        </div>
        <div className="grid justify-items-start gap-2">
          {editionsButton}
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" size="sm" onClick={openYear}>
              <CalendarDays aria-hidden="true" />
              Year
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={openMove}
              disabled={movable.length === 0}
            >
              <FolderInput aria-hidden="true" />
              Move to group folder…
            </Button>
          </div>
        </div>
      </div>

      <Dialog
        open={moveOpen}
        onOpenChange={(next) => !move.isPending && setMoveOpen(next)}
      >
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>Move to the {data.group} group folder</DialogTitle>
            <DialogDescription>
              Each series keeps its own subfolder inside the group folder, and
              its files move with it. The group's own series keeps its folder.
            </DialogDescription>
          </DialogHeader>
          <form
            className="grid gap-4"
            onSubmit={(event) => {
              event.preventDefault();
              void runMove();
            }}
          >
            <ul className="grid max-h-[50vh] gap-2 overflow-y-auto">
              {members.map((member) => (
                <li key={member.comic_id}>
                  <label className="flex items-start gap-2 text-sm">
                    <input
                      type="checkbox"
                      className="mt-1 accent-primary"
                      checked={selected.includes(member.comic_id)}
                      disabled={member.status !== "move"}
                      onChange={() => toggle(member)}
                    />
                    <span className="min-w-0">
                      <span className="font-medium">
                        {member.name ?? member.comic_id}
                      </span>
                      {member.year ? (
                        <span className="text-muted-foreground">
                          {" "}
                          ({member.year})
                        </span>
                      ) : null}
                      {member.needs_confirmation ? (
                        <span className="mono-label ms-2">
                          group from the name
                        </span>
                      ) : null}
                      <span className="mono-meta block break-all">
                        {member.status === "move"
                          ? `${member.current ?? "—"} → ${member.target}`
                          : member.status === "in_place"
                            ? `In place: ${member.target}`
                            : member.reason}
                      </span>
                    </span>
                  </label>
                </li>
              ))}
            </ul>

            {needsConfirm ? (
              <label className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  className="mt-1 accent-primary"
                  checked={confirm}
                  onChange={(event) => setConfirm(event.target.checked)}
                />
                <span>
                  These series really belong to {data.group}
                  <span className="block text-xs text-muted-foreground">
                    Their group comes only from the name before the colon. This
                    saves it as their chosen group.
                  </span>
                </span>
              </label>
            ) : null}

            {moveError ? (
              <p role="alert" className="text-sm text-[var(--status-error)]">
                {moveError}
              </p>
            ) : null}

            <DialogFooter className="gap-2">
              <Button
                type="button"
                variant="outline"
                disabled={move.isPending}
                onClick={() => setMoveOpen(false)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={
                  move.isPending ||
                  selected.length === 0 ||
                  (needsConfirm && !confirm)
                }
                aria-busy={move.isPending}
              >
                {move.isPending
                  ? "Moving…"
                  : `Move ${plural(selected.length, "series", "series")}`}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog
        open={yearOpen}
        onOpenChange={(next) => !setYear.isPending && setYearOpen(next)}
      >
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle>Group folder year and type</DialogTitle>
            <DialogDescription>
              The year and edition type in the {data.group} group folder's name,
              the same for every member. They are saved the first time a series
              moves in, so later additions use the same folder. Each series
              keeps its own edition type for searching.
            </DialogDescription>
          </DialogHeader>
          <form
            className="grid gap-4"
            onSubmit={(event) => {
              event.preventDefault();
              void saveYear(year.trim());
            }}
          >
            <div className="grid gap-1.5">
              <Label htmlFor="group-folder-year">Year</Label>
              <Input
                id="group-folder-year"
                value={year}
                onChange={(event) => setYearText(event.target.value)}
                placeholder="1996"
                inputMode="numeric"
                maxLength={4}
                autoComplete="off"
                autoFocus
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="group-folder-type">Type</Label>
              <Input
                id="group-folder-type"
                value={groupType}
                onChange={(event) => setGroupType(event.target.value)}
                placeholder="TPB"
                maxLength={20}
                autoComplete="off"
              />
            </div>
            {yearError ? (
              <p role="alert" className="text-sm text-[var(--status-error)]">
                {yearError}
              </p>
            ) : null}
            <DialogFooter className="gap-2">
              <Button
                type="button"
                variant="outline"
                disabled={setYear.isPending}
                onClick={() => void saveYear(null)}
              >
                Work it out again
              </Button>
              <Button
                type="submit"
                disabled={setYear.isPending || !/^\d{4}$/.test(year.trim())}
              >
                Save year
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
      {editions}
    </section>
  );
}
