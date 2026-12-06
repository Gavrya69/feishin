import { useEffect, useRef, useState } from 'react';
import { ModalButton } from '/@/shared/components/modal/model-shared';
import { closeAllModals, openModal } from '/@/shared/components/modal/modal';
import { Group } from '/@/shared/components/group/group';
import { Stack } from '/@/shared/components/stack/stack';
import { Text } from '/@/shared/components/text/text';
import { TextInput } from '/@/shared/components/text-input/text-input';

export type YoutubeConnectSubmit = (
    url: string,
    onProgress: (message: string) => void,
    signal: AbortSignal,
) => Promise<boolean | string>;

const YoutubeConnectChannelForm = ({ onSubmit }: { onSubmit: YoutubeConnectSubmit }) => {
    const [url, setUrl] = useState('');
    const [submitting, setSubmitting] = useState(false);
    const [progress, setProgress] = useState('');
    const [formError, setFormError] = useState('');
    const controllerRef = useRef<AbortController | null>(null);

    useEffect(() => () => {
        controllerRef.current?.abort();
        controllerRef.current = null;
    }, []);

    const cancel = () => {
        controllerRef.current?.abort();
        controllerRef.current = null;
        closeAllModals();
    };

    return (
        <form onSubmit={async (event) => {
            event.preventDefault();
            if (!url.trim() || submitting) return;
            const controller = new AbortController();
            controllerRef.current = controller;
            setSubmitting(true);
            setProgress('Ищу канал и подключаюсь к YouTube Data API…');
            setFormError('');
            try {
                const result = await onSubmit(url.trim(), setProgress, controller.signal);
                if (result === true) {
                    if (controllerRef.current === controller) controllerRef.current = null;
                    closeAllModals();
                } else if (typeof result === 'string') {
                    setFormError(result);
                } else if (!controller.signal.aborted) {
                    setFormError('Не удалось подключить канал. Проверь ссылку и доступность YouTube.');
                }
            } finally {
                if (controllerRef.current === controller) controllerRef.current = null;
                setSubmitting(false);
            }
        }}>
            <Stack>
                <TextInput
                    autoFocus
                    label="Ссылка на канал YouTube или @handle"
                    onChange={(event) => setUrl(event.currentTarget.value)}
                    placeholder="https://www.youtube.com/@channel"
                    required
                    value={url}
                />
                {submitting && progress && <Text size="sm">{progress}</Text>}
                {formError && <Text c="red" size="sm">{formError}</Text>}
                <Group justify="flex-end">
                    <ModalButton onClick={cancel} type="button" variant="subtle">Отмена</ModalButton>
                    <ModalButton disabled={!url.trim() || submitting} loading={submitting} type="submit">
                        Подключить канал
                    </ModalButton>
                </Group>
            </Stack>
        </form>
    );
};

export const openYoutubeConnectChannelModal = (onSubmit: YoutubeConnectSubmit) => {
    openModal({
        children: <YoutubeConnectChannelForm onSubmit={onSubmit} />,
        size: 'sm',
        title: 'Подключить YouTube-канал',
    });
};
