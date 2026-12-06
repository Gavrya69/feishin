import { useRef, useState } from 'react';
import clsx from 'clsx';

import styles from './youtube-refresh-button.module.css';
import { ActionIcon, ActionIconProps } from '/@/shared/components/action-icon/action-icon';
import actionIconStyles from '/@/shared/components/action-icon/action-icon.module.css';
import { useLongPress } from '/@/shared/hooks/use-long-press';

interface YoutubeRefreshButtonProps extends Omit<ActionIconProps, 'icon' | 'onClick'> {
    disabled?: boolean;
    loading?: boolean;
    onQuickRefresh: () => void;
    onFullRefresh: () => void;
}

export const YoutubeRefreshButton = ({
    disabled,
    loading,
    onQuickRefresh,
    onFullRefresh,
    ...props
}: YoutubeRefreshButtonProps) => {
    const [pressing, setPressing] = useState(false);
    const suppressClickRef = useRef(false);
    const isDisabled = Boolean(disabled || loading);
    const handlers = useLongPress<HTMLButtonElement>({
        delay: 1000,
        onClick: (event) => {
            event.stopPropagation();
            onQuickRefresh();
        },
        onLongPress: (event) => {
            event.stopPropagation();
            onFullRefresh();
        },
        onStart: () => setPressing(true),
        onFinish: () => setPressing(false),
    });

    return (
        <ActionIcon
            {...props}
            aria-label="Обновить: короткое нажатие — последние видео, удержание 1 секунду — все видео"
            classNames={{ ...props.classNames, root: clsx(actionIconStyles.root, styles.button, props.classNames?.root) }}
            data-pressing={pressing ? 'true' : undefined}
            disabled={isDisabled}
            icon="refresh"
            iconProps={{ size: 'lg', ...props.iconProps }}
            loading={loading}
            onClick={(event) => {
                event.stopPropagation();
                if (suppressClickRef.current) {
                    suppressClickRef.current = false;
                    return;
                }
                if (event.detail === 0 && !isDisabled) onQuickRefresh();
                setPressing(false);
            }}
            onMouseDown={(event) => { event.stopPropagation(); handlers.onMouseDown(event); }}
            onMouseLeave={(event) => { handlers.onMouseLeave(event); setPressing(false); }}
            onMouseUp={handlers.onMouseUp}
            onTouchCancel={(event) => { suppressClickRef.current = false; handlers.onTouchCancel(event); }}
            onTouchEnd={(event) => { suppressClickRef.current = true; handlers.onTouchEnd(event); window.setTimeout(() => { suppressClickRef.current = false; }, 0); }}
            onTouchStart={(event) => { event.stopPropagation(); suppressClickRef.current = false; handlers.onTouchStart(event); }}
            style={{ ...props.style, '--youtube-hold-duration': '1000ms' } as React.CSSProperties}
            tooltip={{ label: 'Короткое нажатие: быстрое обновление · Удерживай 1 секунду: полное обновление', ...props.tooltip }}
            variant="subtle"
        />
    );
};
