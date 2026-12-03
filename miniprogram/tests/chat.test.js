// AI 聊天页面纯逻辑测试
// 用法：node tests/chat.test.js
const path = require('path');
const { createMiniappRuntime } = require('./helpers/miniapp-runtime');
const { useDemoDataSource } = require('./helpers/demo-env');

const ROOT = path.resolve(__dirname, '..');
const rt = createMiniappRuntime(ROOT, useDemoDataSource);
const { wxState, loadPage, assert, assertEq, test, summary } = rt;

function useFakeApi(overrides = {}) {
  const calls = { chat: [], quota: 0, saveKey: [] };
  const fakeApi = {
    async getChatQuota() {
      calls.quota++;
      return overrides.quota || {
        accountType: 'normal',
        quota: { used: 1, limit: 5, remaining: 4, quotaMode: 'quota' }
      };
    },
    async chat(question, history = []) {
      calls.chat.push({ question, history });
      if (overrides.chatError) {
        throw overrides.chatError;
      }
      return overrides.chatResult || {
        answer: '测试回答',
        images: [],
        source: '测试来源',
        quota: { used: 1, limit: 5, remaining: 4, quotaMode: 'quota' },
        accountType: 'normal'
      };
    },
    ...overrides.api
  };
  fakeApi.saveChatKey = async (provider, apiKey) => {
    calls.saveKey.push({ provider, apiKey });
    return { ok: true };
  };
  require.cache[require.resolve(path.join(ROOT, 'utils/api.js'))] = { exports: fakeApi };
  return { calls, fakeApi };
}

async function run() {
  console.log('AI 聊天页面逻辑测试\n');

  await test('额度文案覆盖普通、管理员、自带 Key 三种状态', async () => {
    useFakeApi();
    const chat = loadPage('pages/chat/index.js');
    assertEq(chat.buildQuotaLabel('normal', { remaining: 4, limit: 5 }), '普通账户 · 剩余 4 / 5 次', 'normal quota');
    assertEq(chat.buildQuotaLabel('admin', { remaining: 0 }), '管理员 · 不限额度', 'admin');
    assertEq(chat.buildQuotaLabel('normal', { quotaMode: 'ownkey' }), '普通账户 · 自带 Key · 不计额度', 'ownkey');
  });

  await test('429 QUOTA_EXCEEDED 会进入额度耗尽状态', async () => {
    const error = new Error('HTTP 429: quota exceeded');
    error.code = 'QUOTA_EXCEEDED';
    useFakeApi({ chatError: error });
    const chat = loadPage('pages/chat/index.js');
    await chat.onShow();
    await chat.sendQuickQuestion({ currentTarget: { dataset: { question: '我上次月经是什么时候？' } } });
    assertEq(chat.data.quotaExhausted, true, 'quotaExhausted');
    assertEq(chat.data.messages.length, 1, '只保留用户消息');
    assertEq(chat.data.messages[0].role, 'user', '消息 role');
  });

  await test('快捷问题会调用 api.chat 且参数正确', async () => {
    const { calls } = useFakeApi();
    delete rt.wxState.storage.chat_messages;
    const chat = loadPage('pages/chat/index.js');
    await chat.onShow();
    await chat.sendQuickQuestion({ currentTarget: { dataset: { question: '这个月运动了多少？' } } });
    assertEq(calls.chat.length, 1, 'chat 调用次数');
    assertEq(
      JSON.stringify(calls.chat[0]),
      JSON.stringify({ question: '这个月运动了多少？', history: [] }),
      'chat 参数'
    );
  });

  await test('消息追加顺序为用户在前、助手在后', async () => {
    const imageUrls = [
      'https://mmbiz.qpic.cn/sz_mmbiz_jpg/first/640?wx_fmt=jpeg',
      'https://mmbiz.qpic.cn/sz_mmbiz_jpg/second/640?wx_fmt=jpeg'
    ];
    const { calls } = useFakeApi({
      chatResult: {
        answer: '测试回答',
        images: imageUrls,
        source: '测试来源',
        quota: { used: 1, limit: 5, remaining: 4, quotaMode: 'quota' },
        accountType: 'normal'
      }
    });
    delete rt.wxState.storage.chat_messages;
    const chat = loadPage('pages/chat/index.js');
    await chat.onShow();
    chat.setData({ inputValue: '下次月经大概什么时候来？' });
    await chat.submitQuestion();
    assertEq(
      JSON.stringify(calls.chat[0]),
      JSON.stringify({ question: '下次月经大概什么时候来？', history: [] }),
      '第一条提问不带历史'
    );
    assertEq(chat.data.messages.length, 2, '消息数量');
    assertEq(chat.data.messages[0].role, 'user', '第一条 role');
    assertEq(chat.data.messages[0].content, '下次月经大概什么时候来？', '用户内容');
    assertEq(chat.data.messages[1].role, 'assistant', '第二条 role');
    assertEq(chat.data.messages[1].content, '测试回答', '助手内容');
    assertEq(chat.data.messages[1].source, '测试来源', '助手来源');
    assertEq(JSON.stringify(chat.data.messages[1].images), JSON.stringify(imageUrls), '助手图片');
    assertEq(JSON.stringify(chat.data.messages[0].images), '[]', '用户图片为空');
    assertEq(chat.data.inputValue, '', '发送后清空输入');

    const rebuiltChat = loadPage('pages/chat/index.js');
    rebuiltChat.onLoad();
    assertEq(rebuiltChat.data.messages.length, 2, '重建后消息数量');
    assertEq(rebuiltChat.data.messages[0].content, '下次月经大概什么时候来？', '重建后用户内容');
    assertEq(rebuiltChat.data.messages[1].content, '测试回答', '重建后助手内容');
    assertEq(JSON.stringify(rebuiltChat.data.messages[1].images), JSON.stringify(imageUrls), '重建后助手图片');
    assert(rebuiltChat.data.messages.every((message) => (
      Object.keys(message).every((key) => ['id', 'role', 'content', 'images'].includes(key))
    )), '存储只包含展示消息字段');
  });

  await test('点击图片会用当前消息的 images 全屏预览', async () => {
    const imageUrls = [
      'https://mmbiz.qpic.cn/sz_mmbiz_jpg/first/640?wx_fmt=jpeg',
      'https://mmbiz.qpic.cn/sz_mmbiz_jpg/second/640?wx_fmt=jpeg'
    ];
    useFakeApi({
      chatResult: {
        answer: '测试回答',
        images: imageUrls,
        source: '测试来源'
      }
    });
    const chat = loadPage('pages/chat/index.js');
    await chat.onShow();
    await chat.sendQuickQuestion({ currentTarget: { dataset: { question: '看看照片' } } });

    chat.previewImage({
      currentTarget: { dataset: { index: 1, src: imageUrls[1] } }
    });

    assertEq(
      JSON.stringify(wxState.previewImageCalls),
      JSON.stringify([{ urls: imageUrls, current: imageUrls[1] }]),
      'previewImage 参数'
    );
  });

  await test('发问会从持久化消息取最近 10 条历史', async () => {
    const { calls } = useFakeApi();
    const storedMessages = Array.from({ length: 12 }, (_, index) => ({
      id: `m-${index}`,
      role: index % 2 === 0 ? 'user' : 'assistant',
      content: `消息 ${index}`,
      source: `来源 ${index}`
    }));
    rt.wxState.storage.chat_messages = storedMessages;
    const expectedHistory = storedMessages.slice(-10).map(({ role, content }) => ({ role, content }));
    const chat = loadPage('pages/chat/index.js');
    chat.onLoad();
    await chat.onShow();
    await chat.sendQuickQuestion({ currentTarget: { dataset: { question: '上次来姨妈期间运动有哪些' } } });

    assertEq(calls.chat.length, 1, 'chat 调用次数');
    assertEq(
      JSON.stringify(calls.chat[0]),
      JSON.stringify({ question: '上次来姨妈期间运动有哪些', history: expectedHistory }),
      'chat 历史参数'
    );
    assert(calls.chat[0].history.every((message) => (
      Object.keys(message).every((key) => ['role', 'content'].includes(key))
    )), '历史只包含 role/content');
  });

  await test('本地消息超过 50 条时只恢复最近 50 条', async () => {
    rt.wxState.storage.chat_messages = Array.from({ length: 60 }, (_, index) => ({
      id: `m-${index}`,
      role: index % 2 === 0 ? 'user' : 'assistant',
      content: `消息 ${index}`,
      source: `来源 ${index}`
    }));
    const chat = loadPage('pages/chat/index.js');
    chat.onLoad();
    assertEq(chat.data.messages.length, 50, '页面消息数量');
    assertEq(chat.data.messages[0].id, 'm-10', '最早保留消息');
    assertEq(chat.data.messages[49].id, 'm-59', '最新保留消息');
    assertEq(rt.wxState.storage.chat_messages.length, 50, '存储消息数量');
    assert(rt.wxState.storage.chat_messages.every((message) => (
      Object.keys(message).every((key) => ['id', 'role', 'content', 'images'].includes(key))
    )), '截断后不包含 source / quota 字段');
  });

  await test('恢复本地消息后滚动目标指向最新一条', async () => {
    rt.wxState.storage.chat_messages = [
      { id: 'm-first', role: 'user', content: '最早消息' },
      { id: 'm-middle', role: 'assistant', content: '中间消息' },
      { id: 'm-last', role: 'assistant', content: '最新消息' }
    ];
    const chat = loadPage('pages/chat/index.js');
    chat.onLoad();

    assertEq(chat.data.lastMessageId, 'm-last', 'lastMessageId');
  });

  await test('保存 API Key 会传 provider id', async () => {
    const { calls } = useFakeApi();
    const profile = loadPage('pages/profile/index.js');
    profile.setData({ chatProviderIndex: 0, chatKeyValue: 'test-key' });
    await profile.saveChatKey();
    assertEq(calls.saveKey.length, 1, 'saveChatKey 调用次数');
    assertEq(calls.saveKey[0].provider, 'deepseek', 'provider 参数');
    assertEq(calls.saveKey[0].apiKey, 'test-key', 'apiKey 参数');
  });

  await test('清空聊天记录确认后才删除本机消息', async () => {
    useFakeApi();
    rt.wxState.storage.chat_messages = [{ id: 'm-0', role: 'user', content: '消息 0' }];
    const profile = loadPage('pages/profile/index.js');
    profile.clearChatHistory();
    wxState.modalCalls[0].success({ confirm: false });
    assert(Array.isArray(wxState.storage.chat_messages), '取消确认时保留 chat_messages');

    wxState.modalCalls.length = 0;
    profile.clearChatHistory();
    wxState.modalCalls[0].success({ confirm: true });
    assert(!Object.prototype.hasOwnProperty.call(wxState.storage, 'chat_messages'), '确认清空时删除 chat_messages');
    assertEq(wxState.toastCalls[wxState.toastCalls.length - 1].title, '已清空', '清空成功 toast');
  });

  void wxState;
  summary('AI 聊天页面逻辑');
}

run().catch((error) => {
  console.error(error);
  process.exit(1);
});
