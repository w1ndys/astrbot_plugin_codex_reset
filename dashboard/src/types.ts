// 页面层：会话订阅与轮询状态接口。
export interface Subscription {
  id: number;
  session: string;
  display_name: string;
  remark: string;
  enabled: boolean;
}

export interface SubscriptionsResponse {
  subscriptions: Subscription[];
}

export interface SavedResponse {
  notice: string;
}

export interface StatusResponse {
  baselined: boolean;
  last_seen_id: string;
  last_reset_at: string;
  rounded_24h: number | null;
  rounded_48h: number | null;
  last_error: string;
  last_poll_at: string;
  last_message_count: number;
  source_label: string;
  source_url: string;
}
