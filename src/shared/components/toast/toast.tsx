import type { NotificationData } from '@mantine/notifications';
import type { ReactNode } from 'react';

import {
    cleanNotifications,
    cleanNotificationsQueue,
    hideNotification,
    notifications,
    updateNotification,
} from '@mantine/notifications';
import clsx from 'clsx';

import styles from './toast.module.css';

const getNotificationWidthMode = () => {
    try {
        return JSON.parse(window.localStorage.getItem('notification_width_mode') || '"auto"') === 'fixed' ? 'fixed' : 'auto';
    } catch {
        return window.localStorage.getItem('notification_width_mode') === 'fixed' ? 'fixed' : 'auto';
    }
};

interface NotificationProps extends Omit<NotificationData, 'message'> {
    message?: ReactNode;
    onClose?: () => void;
    type?: 'error' | 'info' | 'success' | 'warning';
}

const getTitle = (type: NotificationProps['type']) => {
    if (type === 'success') return 'Success';
    if (type === 'warning') return 'Warning';
    if (type === 'error') return 'Error';
    return 'Info';
};

const showToast = ({ message, onClose, type, ...props }: NotificationProps) => {
    return notifications.show({
        ...props,
        classNames: {
            body: styles.body,
            closeButton: styles.closeButton,
            description: styles.description,
            loader: styles.loader,
            root: clsx(styles.root, getNotificationWidthMode() === 'fixed' ? styles.fixedWidth : styles.autoWidth, {
                [styles.error]: type === 'error',
                [styles.info]: type === 'info',
                [styles.success]: type === 'success',
                [styles.warning]: type === 'warning',
            }),
            title: styles.title,
        },
        message: message ?? '',
        onClose,
        title: getTitle(type),
        withBorder: true,
        withCloseButton: true,
    });
};

export const toast = {
    clean: cleanNotifications,
    cleanQueue: cleanNotificationsQueue,
    error: (props: NotificationProps) => showToast({ type: 'error', ...props }),
    hide: hideNotification,
    info: (props: NotificationProps) => showToast({ type: 'info', ...props }),
    show: showToast,
    success: (props: NotificationProps) => showToast({ type: 'success', ...props }),
    update: (props: NotificationProps) => {
        const { type, message, onClose, ...rest } = props;
        if (!type) {
            return updateNotification({ ...rest, message, onClose });
        }
        return updateNotification({
            ...rest,
            classNames: {
                body: styles.body,
                closeButton: styles.closeButton,
                description: styles.description,
                loader: styles.loader,
                root: clsx(styles.root, getNotificationWidthMode() === 'fixed' ? styles.fixedWidth : styles.autoWidth, {
                    [styles.error]: type === 'error',
                    [styles.info]: type === 'info',
                    [styles.success]: type === 'success',
                    [styles.warning]: type === 'warning',
                }),
                title: styles.title,
            },
            message: message ?? '',
            onClose,
            title: rest.title ?? getTitle(type),
            withBorder: true,
            withCloseButton: true,
        });
    },
    warn: (props: NotificationProps) => showToast({ type: 'warning', ...props }),
};
