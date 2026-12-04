import { request } from './client';

export const getNotifications = () => request('/notifications/');
export const markAllNotificationsRead = () => request('/notifications/read-all/', { method: 'POST' });
