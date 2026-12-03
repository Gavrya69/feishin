import { createContext, useCallback, useContext, useMemo, useState, type PropsWithChildren } from 'react';
import { useTranslation } from 'react-i18next';

import { controller } from '/@/renderer/api/controller';
import { eventEmitter } from '/@/renderer/events/event-emitter';
import { useCurrentServer, useTagEditorSettings } from '/@/renderer/store';
import { resolveSongPath } from '/@/renderer/utils/resolve-song-path';
import { toast } from '/@/shared/components/toast/toast';
import { LibraryItem, Song } from '/@/shared/types/domain-types';
import { TableColumn } from '/@/shared/types/types';

export type SongTagField =
    | 'title'
    | 'artist'
    | 'album'
    | 'album_artist'
    | 'track_number'
    | 'disc_number'
    | 'date'
    | 'year'
    | 'genre'
    | 'composer'
    | 'comment';

type FieldDraft = { original: string; value: string };
type SongDraft = { fields: Partial<Record<SongTagField, FieldDraft>>; song: Song };
type SongDraftMap = Record<string, SongDraft>;

interface SongTagEditorContextValue {
    cancel: () => void;
    drafts: SongDraftMap;
    getValue: (song: Song, field: SongTagField) => string;
    isEditing: boolean;
    isSaving: boolean;
    save: () => Promise<void>;
    start: () => void;
    update: (song: Song, field: SongTagField, value: string) => void;
}

const SongTagEditorContext = createContext<SongTagEditorContextValue | null>(null);

export const getSongTagFieldForColumn = (column: TableColumn): SongTagField | null => {
    switch (column) {
        case TableColumn.TITLE:
            return 'title';
        case TableColumn.ARTIST:
            return 'artist';
        case TableColumn.ALBUM:
            return 'album';
        case TableColumn.ALBUM_ARTIST:
            return 'album_artist';
        case TableColumn.TRACK_NUMBER:
            return 'track_number';
        case TableColumn.DISC_NUMBER:
            return 'disc_number';
        case TableColumn.DATE:
            return 'date';
        case TableColumn.YEAR:
            return 'year';
        case TableColumn.GENRE:
        case TableColumn.GENRE_BADGE:
            return 'genre';
        case TableColumn.COMPOSER:
            return 'composer';
        case TableColumn.COMMENT:
            return 'comment';
        default:
            return null;
    }
};

const readSongTagValue = (song: Song, field: SongTagField): string => {
    switch (field) {
        case 'title':
            return song.tags?.title?.[0] ?? song.name ?? '';
        case 'artist': {
            const taggedArtists = song.tags?.artist;
            if (taggedArtists?.length) return taggedArtists.join('; ');
            if (song.artists?.length) return song.artists.map((artist) => artist.name).join('; ');
            return song.artistName ?? '';
        }
        case 'album':
            return song.tags?.album?.[0] ?? song.album ?? '';
        case 'album_artist': {
            const taggedArtists = song.tags?.albumartist;
            if (taggedArtists?.length) return taggedArtists.join('; ');
            if (song.albumArtists?.length) {
                return song.albumArtists.map((artist) => artist.name).join('; ');
            }
            return song.albumArtistName ?? '';
        }
        case 'track_number':
            return String(song.trackNumber ?? '');
        case 'disc_number':
            return String(song.discNumber ?? '');
        case 'date':
            return song.tags?.date?.[0] ?? song.date ?? (song.year ? String(song.year) : '');
        case 'year':
            return String(song.year ?? song.date?.slice(0, 4) ?? '');
        case 'genre': {
            const taggedGenres = song.tags?.genre;
            if (taggedGenres?.length) return taggedGenres.join('; ');
            return song.genres?.map((genre) => genre.name).join('; ') ?? '';
        }
        case 'composer': {
            const taggedComposers = song.tags?.composer;
            if (taggedComposers?.length) return taggedComposers.join('; ');
            return song.participants?.composer?.map((artist) => artist.name).join('; ') ?? '';
        }
        case 'comment':
            return song.tags?.comment?.[0] ?? song.comment ?? '';
        default:
            return '';
    }
};

const toBridgeValue = (field: SongTagField, value: string): string | string[] => {
    if (['artist', 'album_artist', 'genre', 'composer'].includes(field)) {
        return value.split(';').map((part) => part.trim()).filter(Boolean);
    }
    return value.trim();
};

const tagValuesEqual = (field: SongTagField, left: string, right: string): boolean =>
    JSON.stringify(toBridgeValue(field, left)) === JSON.stringify(toBridgeValue(field, right));

const responseError = async (response: Response): Promise<string> => {
    const body = await response.json().catch(() => null);
    return body?.detail || body?.message || `HTTP ${response.status}`;
};

export const SongTagEditorProvider = ({ children }: PropsWithChildren) => {
    const { t } = useTranslation();
    const server = useCurrentServer();
    const { triggerRescan } = useTagEditorSettings();
    const [isEditing, setIsEditing] = useState(false);
    const [isSaving, setIsSaving] = useState(false);
    const [drafts, setDrafts] = useState<SongDraftMap>({});

    const start = useCallback(() => {
        setDrafts({});
        setIsEditing(true);
    }, []);

    const cancel = useCallback(() => {
        if (isSaving) return;
        setDrafts({});
        setIsEditing(false);
    }, [isSaving]);

    const getValue = useCallback(
        (song: Song, field: SongTagField) =>
            drafts[song.id]?.fields[field]?.value ?? readSongTagValue(song, field),
        [drafts],
    );

    const update = useCallback((song: Song, field: SongTagField, value: string) => {
        const original = readSongTagValue(song, field);
        setDrafts((current) => {
            const previous = current[song.id];
            const fields = { ...(previous?.fields ?? {}) };
            if (tagValuesEqual(field, value, original)) {
                delete fields[field];
            } else {
                fields[field] = { original, value };
            }
            if (Object.keys(fields).length === 0) {
                const next = { ...current };
                delete next[song.id];
                return next;
            }
            return { ...current, [song.id]: { song, fields } };
        });
    }, []);

    const save = useCallback(async () => {
        if (isSaving) return;
        const pending = Object.entries(drafts).map(([id, draft]) => ({
            id,
            draft,
            changed: Object.fromEntries(
                Object.entries(draft.fields)
                    .filter(([field, value]) =>
                        value &&
                        !tagValuesEqual(field as SongTagField, value.value, value.original),
                    )
                    .map(([field, value]) => [
                        field === 'year' ? 'date' : field,
                        toBridgeValue(field as SongTagField, value!.value),
                    ]),
            ),
        }));
        const changes = pending.filter((item) => Object.keys(item.changed).length > 0);

        if (changes.length === 0) {
            setIsEditing(false);
            setDrafts({});
            return;
        }

        setIsSaving(true);
        const savedIds: string[] = [];
        const errors: string[] = [];

        const queue = [...changes];
        const workerCount = Math.min(4, queue.length);
        await Promise.all(
            Array.from({ length: workerCount }, async () => {
                while (queue.length > 0) {
                    const item = queue.shift();
                    if (!item) return;

                    const sourcePath = resolveSongPath(item.draft.song.path) ?? item.draft.song.path;
                    if (!sourcePath) {
                        errors.push(`${item.draft.song.name}: ${t('page.trackList.tagEditor.noPath', 'нет локального пути')}`);
                        continue;
                    }

                    try {
                        const response = await fetch('http://127.0.0.1:8765/public/tags/write-path', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ path: sourcePath, tags: item.changed }),
                        });
                        if (!response.ok) throw new Error(await responseError(response));
                        savedIds.push(item.id);
                    } catch (error) {
                        errors.push(`${item.draft.song.name}: ${error instanceof Error ? error.message : String(error)}`);
                    }
                }
            }),
        );

        setDrafts((current) =>
            Object.fromEntries(Object.entries(current).filter(([id]) => !savedIds.includes(id))),
        );

        if (savedIds.length > 0 && server?.id) {
            if (server.isAdmin && triggerRescan) {
                try {
                    await controller.refreshItems({
                        apiClientProps: { serverId: server.id },
                        query: { ids: savedIds },
                    });
                } catch {
                    // A scan request is best-effort; the tag writes have already succeeded.
                }
            }
            eventEmitter.emit('TAG_EDITED', {
                id: savedIds,
                itemType: LibraryItem.SONG,
                serverId: server.id,
            });
        }

        setIsSaving(false);
        if (errors.length > 0) {
            toast.error({
                message: `${savedIds.length} ${t('page.trackList.tagEditor.saved', 'сохранено')}, ${errors.length} ${t('page.trackList.tagEditor.failed', 'не удалось сохранить')}\n${errors.slice(0, 4).join('\n')}`,
                title: t('error.generalError', 'Ошибка'),
            });
            return;
        }

        setIsEditing(false);
        setDrafts({});
        toast.success({
            message: t('page.trackList.tagEditor.savedMessage', 'Изменения тегов сохранены'),
        });
    }, [drafts, isSaving, server, t, triggerRescan]);

    const value = useMemo(
        () => ({ cancel, drafts, getValue, isEditing, isSaving, save, start, update }),
        [cancel, drafts, getValue, isEditing, isSaving, save, start, update],
    );

    return <SongTagEditorContext.Provider value={value}>{children}</SongTagEditorContext.Provider>;
};

export const useSongTagEditorOptional = () => useContext(SongTagEditorContext);

export const useSongTagEditor = (): SongTagEditorContextValue => {
    const context = useSongTagEditorOptional();
    if (!context) {
        throw new Error('useSongTagEditor must be used within SongTagEditorProvider');
    }
    return context;
};
