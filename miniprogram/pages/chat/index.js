const api = require('../../utils/api');
const share = require('../../utils/share');

const CHAT_MESSAGES_STORAGE_KEY = 'chat_messages';
const CHAT_MESSAGE_STORAGE_LIMIT = 50;
const CHAT_HISTORY_LIMIT = 10;

Page({
  data: {
    messages: [],
    inputValue: '',
    sending: false,
    quotaLoading: true,
    quotaLoadFailed: false,
    quotaExhausted: false,
    quotaLabel: '额度加载中…',
    quickQuestions: [
      '我上次月经是什么时候？',
      '这个月运动了多少？',
      '下次月经大概什么时候来？'
    ],
    lastMessageId: ''
  },

  onLoad() {
    const messages = this.normalizeMessages(wx.getStorageSync(CHAT_MESSAGES_STORAGE_KEY));
    this.setData({ messages, lastMessageId: messages.length ? messages[messages.length - 1].id : '' });
    this.persistMessages(messages);
  },

  async onShow() {
    share.enableShareMenu();
    await this.loadQuota();
  },

  async loadQuota() {
    this.setData({ quotaLoading: true, quotaLoadFailed: false });
    try {
      const result = await api.getChatQuota();
      this.applyQuota(result);
    } catch (error) {
      this.setData({
        quotaLoading: false,
        quotaLoadFailed: true,
        quotaLabel: '额度加载失败'
      });
    }
  },

  applyQuota(result = {}) {
    const quota = result.quota || {};
    const accountType = result.accountType || 'normal';
    const quotaMode = quota.quotaMode || result.quotaMode || 'quota';
    const quotaExhausted = accountType !== 'admin'
      && quotaMode === 'quota'
      && Number(quota.remaining || 0) <= 0;
    this.setData({
      accountType,
      quota,
      quotaMode,
      quotaLabel: this.buildQuotaLabel(accountType, quota),
      quotaExhausted,
      quotaLoading: false,
      quotaLoadFailed: false
    });
  },

  buildQuotaLabel(accountType, quota = {}) {
    const quotaMode = quota.quotaMode || 'quota';
    if (accountType === 'admin') {
      return '管理员 · 不限额度';
    }
    if (quotaMode === 'ownkey') {
      return '普通账户 · 自带 Key · 不计额度';
    }
    return `普通账户 · 剩余 ${Number(quota.remaining || 0)} / ${Number(quota.limit || 0)} 次`;
  },

  normalizeMessages(messages) {
    if (!Array.isArray(messages)) {
      return [];
    }
    return messages.slice(-CHAT_MESSAGE_STORAGE_LIMIT).map(message => ({
      ...message,
      images: Array.isArray(message.images) ? message.images.slice(0, 9) : []
    }));
  },

  buildChatHistory(messages) {
    return this.normalizeMessages(messages).slice(-CHAT_HISTORY_LIMIT).map(({ role, content }) => ({
      role,
      content
    }));
  },

  persistMessages(messages) {
    wx.setStorageSync(CHAT_MESSAGES_STORAGE_KEY, messages.map(({ id, role, content, images }) => ({
      id,
      role,
      content,
      images
    })));
  },

  appendMessage(message, extra = {}) {
    const messages = this.normalizeMessages(this.data.messages.concat(message));
    this.setData(Object.assign({ messages, lastMessageId: message.id }, extra));
    this.persistMessages(messages);
  },

  onInput(event) {
    this.setData({ inputValue: event.detail.value });
  },

  sendQuickQuestion(event) {
    const question = event.currentTarget.dataset.question;
    return this.sendQuestion(question);
  },

  async submitQuestion() {
    const question = this.data.inputValue;
    const sent = await this.sendQuestion(question);
    if (sent) {
      this.setData({ inputValue: '' });
    }
  },

  async sendQuestion(question) {
    const text = String(question || '').trim();
    if (!text || this.data.sending || this.data.quotaExhausted || this.data.quotaLoading) {
      return false;
    }

    const history = this.buildChatHistory(this.data.messages);
    const userMessage = { id: `u-${Date.now()}`, role: 'user', content: text, images: [] };
    this.setData({ sending: true });
    this.appendMessage(userMessage);

    try {
      const result = await api.chat(text, history);
      const assistantMessage = {
        id: `a-${Date.now()}`,
        role: 'assistant',
        content: result.answer || '',
        source: result.source || '',
        images: Array.isArray(result.images) ? result.images.slice(0, 9) : []
      };
      this.appendMessage(assistantMessage, { lastMessageId: assistantMessage.id });
      if (result.accountType || result.quota) {
        this.applyQuota(result);
      }
      return true;
    } catch (error) {
      if (error && error.code === 'QUOTA_EXCEEDED') {
        this.setData({
          quotaExhausted: true,
          quotaLabel: '普通账户 · 剩余 0 次'
        });
      } else {
        wx.showToast({ title: '请求失败，请稍后再试', icon: 'none' });
      }
      return false;
    } finally {
      this.setData({ sending: false });
    }
  },

  previewImage(event) {
    const index = Number(event.currentTarget.dataset.index);
    const message = this.data.messages[index];
    const images = Array.isArray(message && message.images) ? message.images : [];
    wx.previewImage({
      urls: images,
      current: event.currentTarget.dataset.src
    });
  },

  goProfile() {
    wx.reLaunch({ url: '/pages/profile/index' });
  },

  onShareAppMessage() {
    return share.getShareMessage({ title: '姨妈记录 · AI 聊天' });
  },

  onShareTimeline() {
    return share.getShareMessage({ title: '姨妈记录 · AI 聊天' });
  }
});
