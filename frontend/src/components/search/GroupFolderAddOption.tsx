/**
 * Fork: in the add dialog, offer to put a collected edition straight into its
 * group folder ("Blade of the Immortal: Blood of a Thousand" into the "Blade of
 * the Immortal" folder), with the folder it would get.
 */
import type { GroupFolderAddChoice } from "@/components/search/useGroupFolderAddChoice";

export function GroupFolderAddOption({
  choice,
}: {
  choice: GroupFolderAddChoice;
}) {
  const { preview } = choice;
  if (!preview) return null;
  return (
    <label className="flex items-start gap-2 text-sm">
      <input
        type="checkbox"
        className="mt-1 accent-primary"
        checked={choice.checked}
        onChange={(event) => choice.setChecked(event.target.checked)}
      />
      <span className="min-w-0">
        Put it in the {preview.group} group folder
        <span className="mono-meta block break-all">{preview.folder}</span>
        <span className="block text-xs text-muted-foreground">
          {preview.members > 0
            ? `${preview.members} other series of this group are in the library.`
            : "No other series of this group is in the library yet."}{" "}
          The edition type and the year come from ComicVine after the add.
        </span>
      </span>
    </label>
  );
}
