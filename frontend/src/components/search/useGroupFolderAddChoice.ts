/**
 * Fork: the add dialog's group-folder choice. Previews the group folder a
 * collected edition would go into; the tick starts on only when the group
 * already has members in the library.
 */
import { useState } from "react";
import {
  useGroupFolderPreview,
  type GroupFolderPreview,
} from "@/hooks/useSeriesPlacement";
import type { SearchResult } from "@/types";

export interface GroupFolderAddChoice {
  preview: GroupFolderPreview | null;
  checked: boolean;
  setChecked: (checked: boolean) => void;
  /** The group to ask for on add, or null. */
  group: string | null;
}

export function useGroupFolderAddChoice(
  comic: SearchResult,
  root: string | null,
  enabled: boolean,
): GroupFolderAddChoice {
  const query = useGroupFolderPreview(
    {
      name: comic.comicname ?? comic.name,
      publisher: comic.publisher ?? null,
      year: comic.comicyear ?? comic.start_year ?? null,
      root,
    },
    enabled && root !== null,
  );
  const data = query.data;
  const preview =
    enabled && root !== null && data?.enabled && data.group && data.folder
      ? data
      : null;
  // The operator's tick, for the root it was given under; a new root starts over.
  const [override, setOverride] = useState<{
    root: string | null;
    value: boolean;
  } | null>(null);
  const checked =
    override && override.root === root
      ? override.value
      : Boolean(preview && preview.members > 0);
  return {
    preview,
    checked: Boolean(preview) && checked,
    setChecked: (value) => setOverride({ root, value }),
    group: preview && checked ? preview.group : null,
  };
}
