import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

import styles from './sidebar-syncthing.module.css';

import { useGeneralSettings } from '/@/renderer/store';
import { Group } from '/@/shared/components/group/group';
import { Icon } from '/@/shared/components/icon/icon';
import { Stack } from '/@/shared/components/stack/stack';
import { Text } from '/@/shared/components/text/text';

type DeviceStatus = {
    id: string;
    name?: string | null;
    connected: boolean;
};

type FolderStatus = {
    id: string;
    label: string;
    state: string;
    need_items?: number;
    need_bytes?: number;
    pull_errors?: number;
};

type ChangeStatus = {
    id?: number;
    device?: string;
    action?: string;
    item_type?: string;
    folder?: string;
    path?: string;
    time?: string;
};

type SyncthingStatus = {
    state: string;
    my_id?: string;
    message?: string;
    devices?: DeviceStatus[];
    folders?: FolderStatus[];
    speed?: { download: number; upload: number };
    recent_changes?: ChangeStatus[];
    summary?: { connected_devices: number; pending_items: number; pending_bytes: number };
};

const formatBytes = (value: number) => {
    if (!Number.isFinite(value) || value <= 0) return '0 B/s';
    const units = ['B/s', 'KB/s', 'MB/s', 'GB/s'];
    let size = value;
    let unit = 0;
    while (size >= 1024 && unit < units.length - 1) {
        size /= 1024;
        unit += 1;
    }
    return `${size.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`;
};

const formatBytesTotal = (value: number) => {
    if (!Number.isFinite(value) || value <= 0) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let size = value;
    let unit = 0;
    while (size >= 1024 && unit < units.length - 1) {
        size /= 1024;
        unit += 1;
    }
    return `${size.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`;
};

const stateLabel = (state: string) => {
    switch (state) {
        case 'synced':
        case 'idle':
            return 'Актуально';
        case 'syncing':
        case 'scanning':
        case 'preparing':
            return 'Обрабатывается';
        case 'offline':
        case 'not_configured':
            return 'Нет соединения';
        case 'error':
            return 'Ошибка';
        case 'paused':
            return 'Приостановлено';
        default:
            return state || 'Неизвестно';
    }
};

const stateClass = (state: string) => {
    if (['synced', 'idle'].includes(state)) return styles.stateSynced;
    if (['syncing', 'scanning', 'preparing'].includes(state)) return styles.stateSyncing;
    if (['offline', 'not_configured'].includes(state)) return styles.stateOffline;
    return styles.stateError;
};

const changeActionLabel = (action?: string) => {
    const labels: Record<string, string> = {
        added: 'создано',
        created: 'создано',
        deleted: 'удалено',
        removed: 'удалено',
        modified: 'изменено',
        updated: 'изменено',
        changed: 'изменено',
        renamed: 'переименовано',
    };
    return labels[action?.toLowerCase() ?? ''] ?? action ?? 'изменено';
};

const changeTypeLabel = (type?: string) => {
    const labels: Record<string, string> = {
        file: 'файл',
        directory: 'папка',
        dir: 'папка',
        symlink: 'ссылка',
    };
    return labels[type?.toLowerCase() ?? ''] ?? type ?? 'объект';
};

const formatChangeTime = (value?: string) => {
    if (!value) return '';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    const pad = (part: number) => String(part).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
};

export const SidebarSyncthing = () => {
    const { t } = useTranslation();
    const settings = useGeneralSettings();
    const syncthingUrl = /^https?:\/\//i.test(settings.sidebarSyncthingUrl.trim())
        ? settings.sidebarSyncthingUrl.trim()
        : '';
    const [status, setStatus] = useState<SyncthingStatus | null>(null);
    const [failed, setFailed] = useState(false);

    useEffect(() => {
        if (!settings.sidebarSyncthingEnabled) return undefined;
        let cancelled = false;
        const refresh = async () => {
            try {
                const response = await fetch('http://127.0.0.1:8765/public/syncthing/status', {
                    cache: 'no-store',
                });
                if (!response.ok) throw new Error(`HTTP ${response.status}`);
                const result = (await response.json()) as SyncthingStatus;
                if (!cancelled) {
                    setStatus(result);
                    setFailed(false);
                }
            } catch {
                if (!cancelled) setFailed(true);
            }
        };
        void refresh();
        const timer = window.setInterval(refresh, 10000);
        return () => {
            cancelled = true;
            window.clearInterval(timer);
        };
    }, [settings.sidebarSyncthingEnabled]);

    if (!settings.sidebarSyncthingEnabled) return null;

    const offline = failed || !status || status.state === 'offline' || status.state === 'not_configured';

    return (
        <Stack className={styles.panel} gap="sm">
            <Group className={styles.statusBar} align="center" justify="space-between" gap="xs" wrap="nowrap">
                <Text className={styles.statusText} c="dimmed" size="sm">
                    {offline
                        ? (failed ? 'Feishin Bridge недоступен' : stateLabel(status?.state ?? 'offline'))
                        : ['syncing', 'scanning', 'preparing'].includes(status?.state ?? '')
                            ? stateLabel(status?.state ?? '')
                            : status?.summary?.pending_items && status.summary.pending_items > 0
                                ? `${t('page.sidebar.syncthingPending')}: ${status.summary.pending_items} ${t('page.sidebar.syncthingFiles')}`
                                : t('page.sidebar.syncthingUpToDate')}
                </Text>
                {syncthingUrl && (
                    <a
                        aria-label={t('page.sidebar.syncthingOpen')}
                        className={styles.summaryLink}
                        href={syncthingUrl}
                        rel="noopener noreferrer"
                        target="_blank"
                        title={t('page.sidebar.syncthingOpen')}
                    >
                        <Icon icon="externalLink" size="sm" />
                    </a>
                )}
            </Group>
            {offline ? null : (
                <>
                    {settings.sidebarSyncthingDevices && (
                        <Stack gap={6}>
                            <Text className={styles.sectionTitle} c="dimmed" size="sm">{t('page.sidebar.syncthingDevices')}</Text>
                            <Group gap="xs" wrap="nowrap">
                                <span className={`${styles.dot} ${status?.my_id ? styles.stateSynced : styles.stateOffline}`} />
                                <Text className={styles.truncate} size="xs">{t('page.sidebar.syncthingThisDevice')}</Text>
                                <Text c="dimmed" size="xs">{status?.my_id ? t('page.sidebar.syncthingLocal') : '—'}</Text>
                            </Group>
                            {(status?.devices ?? []).map((device) => (
                                <Group gap="xs" key={device.id} wrap="nowrap">
                                    <span className={`${styles.dot} ${device.connected ? (status?.state === 'syncing' ? styles.stateSyncing : styles.stateSynced) : styles.stateOffline}`} />
                                    <Text className={styles.truncate} size="xs">{device.name || device.id.slice(0, 10)}</Text>
                                    <Text c="dimmed" size="xs">{device.connected ? t('page.sidebar.syncthingConnected') : t('page.sidebar.syncthingDisconnected')}</Text>
                                </Group>
                            ))}
                        </Stack>
                    )}

                    {settings.sidebarSyncthingSpeed && (
                        <Stack gap={4}>
                            <Group gap="xs" wrap="nowrap">
                                <Icon icon="arrowDown" size="xs" />
                                <Text size="xs">{formatBytes(status?.speed?.download ?? 0)}</Text>
                            </Group>
                            <Group gap="xs" wrap="nowrap">
                                <Icon icon="arrowUp" size="xs" />
                                <Text size="xs">{formatBytes(status?.speed?.upload ?? 0)}</Text>
                            </Group>
                        </Stack>
                    )}

                    {settings.sidebarSyncthingFolders && (status?.folders?.length ?? 0) > 0 && (
                        <Stack gap={6}>
                            <Text c="dimmed" size="xs">{t('page.sidebar.syncthingFolders')}</Text>
                            {status?.folders?.map((folder) => (
                                <Stack gap={2} key={folder.id}>
                                    <Group gap="xs" wrap="nowrap">
                                        <span className={`${styles.dot} ${stateClass(folder.state)}`} />
                                        <Text className={styles.truncate} size="xs">{folder.label}</Text>
                                    </Group>
                                    <Text c="dimmed" size="xs">
                                        {stateLabel(folder.state)}
                                        {(folder.need_items ?? 0) > 0 ? ` · ${folder.need_items} ${t('page.sidebar.syncthingFiles')}` : ''}
                                        {(folder.need_bytes ?? 0) > 0 ? ` · ${formatBytesTotal(folder.need_bytes ?? 0)}` : ''}
                                    </Text>
                                </Stack>
                            ))}
                        </Stack>
                    )}

                    {settings.sidebarSyncthingChanges && (status?.recent_changes?.length ?? 0) > 0 && (
                        <Stack className={styles.changes} gap={6}>
                            <Text c="dimmed" size="sm">{t('page.sidebar.syncthingChanges')}</Text>
                            {status?.recent_changes?.slice(0, settings.sidebarSyncthingChangeCount).map((change, index) => (
                                <Stack
                                    className={styles.changeItem}
                                    gap={4}
                                    key={change.id ?? `${change.time ?? ''}-${change.path ?? ''}-${index}`}
                                >
                                    <Group className={styles.changeHeader} justify="space-between" gap="xs" wrap="nowrap">
                                        <Group className={styles.changeActor} gap={6} wrap="nowrap">
                                            <Text className={styles.changeDevice} size="sm">{change.device || 'Устройство'}</Text>
                                            <Text className={styles.changeAction} size="sm">{changeActionLabel(change.action)}</Text>
                                        </Group>
                                        <Text className={styles.changeTime} size="xs">{formatChangeTime(change.time)}</Text>
                                    </Group>
                                    <Group className={styles.changeDetails} gap={6} wrap="wrap">
                                        <Text size="sm">{changeTypeLabel(change.item_type)}</Text>
                                        {change.folder && <Text size="sm">· {change.folder}</Text>}
                                    </Group>
                                    {change.path && (
                                        <Text className={styles.changePath} size="sm" title={change.path}>
                                            {change.path}
                                        </Text>
                                    )}
                                </Stack>
                            ))}
                        </Stack>
                    )}
                </>
            )}
        </Stack>
    );
};
