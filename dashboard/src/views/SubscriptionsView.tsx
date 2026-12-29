// 订阅管理：通过完整 AstrBot 会话 ID 管理任意平台的主动推送目标。
import {
  Button,
  Card,
  Form,
  Input,
  Modal,
  Popconfirm,
  Space,
  Switch,
  Table,
  Typography,
  App as AntdApp,
} from "antd";
import type { TableProps } from "antd";
import { useEffect, useState } from "react";

import type { Subscription, SubscriptionsResponse } from "../types";
import { apiGet, apiPost, readError } from "../bridge";
import type { SavedResponse } from "../types";

type FormValues = {
  session: string;
  remark: string;
  enabled: boolean;
};

// 展示完整会话和别名，允许编辑目标、备注与开关。
export default function SubscriptionsView() {
  const { message } = AntdApp.useApp();
  const [form] = Form.useForm<FormValues>();
  const [items, setItems] = useState<Subscription[]>([]);
  const [loading, setLoading] = useState(true);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Subscription | null>(null);
  const [saving, setSaving] = useState(false);
  const [togglingId, setTogglingId] = useState<number | null>(null);

  // 重新读取订阅与宿主别名。
  async function load() {
    setLoading(true);
    try {
      const data = await apiGet<SubscriptionsResponse>("subscriptions");
      setItems(data.subscriptions);
    } catch (error) {
      message.error(readError(error));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  // 新订阅默认开启。
  function openCreate() {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({ session: "", remark: "", enabled: true });
    setModalOpen(true);
  }

  // 回填完整会话，避免别名被保存为地址。
  function openEdit(record: Subscription) {
    setEditing(record);
    form.setFieldsValue({
      session: record.session,
      remark: record.remark,
      enabled: record.enabled,
    });
    setModalOpen(true);
  }

  // 保存后从服务器重新读取。
  async function submit() {
    const values = await form.validateFields();
    setSaving(true);
    try {
      // 改址沿用原行号，新增不传 ID。
      const result = editing
        ? await apiPost<SavedResponse>("subscriptions/update", { ...values, id: editing.id })
        : await apiPost<SavedResponse>("subscriptions", values);
      // 通知失败时仍然保留已保存的记录。
      if (result.notice) {
        message.warning(result.notice);
      } else {
        message.success("订阅已保存");
      }
      setModalOpen(false);
      await load();
    } catch (error) {
      message.error(readError(error));
    } finally {
      setSaving(false);
    }
  }

  // 只在开关写入成功后更新列表。
  async function toggle(record: Subscription, checked: boolean) {
    setTogglingId(record.id);
    try {
      const result = await apiPost<SavedResponse>("subscriptions/update", {
        id: record.id,
        session: record.session,
        remark: record.remark,
        enabled: checked,
      });
      // 操作者需要知道开关通知没有送达。
      if (result.notice) message.warning(result.notice);
      setItems((prev) =>
        prev.map((item) => (item.id === record.id ? { ...item, enabled: checked } : item)),
      );
    } catch (error) {
      message.error(readError(error));
    } finally {
      setTogglingId(null);
    }
  }

  // 删除时只提交行号。
  async function remove(id: number) {
    try {
      await apiPost("subscriptions/delete", { id });
      message.success("订阅已删除");
      await load();
    } catch (error) {
      message.error(readError(error));
    }
  }

  const columns: TableProps<Subscription>["columns"] = [
    { title: "ID", dataIndex: "id", width: 64 },
    {
      title: "会话",
      dataIndex: "display_name",
      width: 360,
      render: (_: string, record: Subscription) => (
        <Space orientation="vertical" size={0}>
          {record.display_name !== record.session && (
            <Typography.Text strong>{record.display_name}</Typography.Text>
          )}
          <Typography.Text className="session-id" type="secondary" copyable>
            {record.session}
          </Typography.Text>
        </Space>
      ),
    },
    { title: "备注", dataIndex: "remark", render: (value: string) => value || "-" },
    {
      title: "启用",
      dataIndex: "enabled",
      width: 90,
      render: (_: boolean, record: Subscription) => (
        <Switch
          checked={record.enabled}
          loading={togglingId === record.id}
          onChange={(checked) => void toggle(record, checked)}
        />
      ),
    },
    {
      title: "操作",
      width: 140,
      render: (_: unknown, record: Subscription) => (
        <Space>
          <Button type="link" onClick={() => openEdit(record)}>
            编辑
          </Button>
          <Popconfirm title="删除这条订阅？" onConfirm={() => void remove(record.id)}>
            <Button type="link" danger>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <>
      <Card
        title="订阅管理"
        extra={
          <Button type="primary" onClick={openCreate}>
            新增订阅
          </Button>
        }
      >
        <p className="hint">开启或关闭时会向对应会话发送确认通知。只改备注不发通知。</p>
        <Table
          rowKey="id"
          columns={columns}
          dataSource={items}
          loading={loading}
          pagination={false}
          scroll={{ x: 780 }}
        />
      </Card>
      <Modal
        title={editing ? "编辑订阅" : "新增订阅"}
        open={modalOpen}
        onOk={() => void submit()}
        confirmLoading={saving}
        onCancel={() => setModalOpen(false)}
      >
        <Form form={form} layout="vertical">
          <Form.Item
            label="AstrBot 会话 ID"
            name="session"
            rules={[{ required: true, message: "填完整会话 ID" }]}
            extra="粘贴完整会话 ID，例如 snowluma:GroupMessage:123456 或 lark:FriendMessage:ou_xxx。"
          >
            <Input maxLength={512} placeholder="实例ID:消息类型:会话ID" />
          </Form.Item>
          <Form.Item name="remark" label="备注">
            <Input maxLength={40} placeholder="最多 40 字" />
          </Form.Item>
          <Form.Item name="enabled" label="启用" valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
