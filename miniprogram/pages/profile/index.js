const chatProviders = [
  { id: 'deepseek', label: 'DeepSeek' },
  { id: 'kimi', label: 'Kimi' },
  { id: 'glm', label: 'GLM' }
];
const chatProviderLabels = chatProviders.map((provider) => provider.label);

const app = getApp();
const api = require('../../utils/api');
const share = require('../../utils/share');

Page({
  data: {
    profile: {},
    settings: {
      avgCycleDays: 29,
      avgPeriodDays: 6,
      remindBeforeDays: 2,
      reminderTime: '21:00',
      sportsPreference: []
    },
    sportsPreferenceCount: 0,
    quota: {},
    accountType: '',
    accountTypeText: '加载中…',
    chatQuotaText: '加载中…',
    chatKeyText: '未配置',
    chatProviders,
    chatProviderLabels,
    chatProviderIndex: 0,
    chatKeyValue: '',
    chatKeyEditorVisible: false,
    savingChatKey: false
  },

  async onShow() {
    share.enableShareMenu();
    const result = await app.bootstrap();
    const settings = result.settings || this.data.settings;
    this.setData({
      profile: result.user || {},
      settings,
      sportsPreferenceCount: Array.isArray(settings.sportsPreference)
        ? settings.sportsPreference.length
        : 0
    });
    await this.loadChatQuota();
  },

  async loadChatQuota() {
    try {
      const result = await api.getChatQuota();
      this.applyChatQuota(result);
    } catch (error) {
      this.setData({
        accountTypeText: '暂不可用',
        chatQuotaText: '暂不可用'
      });
    }
  },

  applyChatQuota(result = {}) {
    const quota = result.quota || {};
    const accountType = result.accountType || 'normal';
    const quotaMode = quota.quotaMode || result.quotaMode || 'quota';
    let chatQuotaText;
    if (accountType === 'admin') {
      chatQuotaText = '不限额度';
    } else if (quotaMode === 'ownkey') {
      chatQuotaText = '不计额度';
    } else {
      chatQuotaText = `${Number(quota.remaining || 0)} / ${Number(quota.limit || 0)}`;
    }
    this.setData({
      accountType,
      quota,
      accountTypeText: accountType === 'admin' ? '管理员' : '普通账户',
      chatQuotaText,
      chatKeyText: quotaMode === 'ownkey' ? '已配置' : '未配置'
    });
  },

  editSection(event) {
    const section = (event && event.currentTarget && event.currentTarget.dataset.section) || 'cycle';
    wx.navigateTo({
      url: `/pages/setup/index?section=${section}`
    });
  },

  syncNow() {
    wx.showToast({
      title: '已同步',
      icon: 'success'
    });
  },

  clearChatHistory() {
    wx.showModal({
      title: '清空聊天记录',
      content: '只清空本机展示，不影响已保存的数据',
      confirmText: '清空',
      cancelText: '取消',
      success: (result) => {
        if (!result.confirm) {
          return;
        }
        wx.removeStorageSync('chat_messages');
        wx.showToast({
          title: '已清空',
          icon: 'success'
        });
      }
    });
  },

  openChatKeyEditor() {
    this.setData({ chatKeyEditorVisible: true });
  },

  closeChatKeyEditor() {
    this.setData({ chatKeyEditorVisible: false });
  },

  onChatProviderChange(event) {
    this.setData({ chatProviderIndex: Number(event.detail.value) || 0 });
  },

  onChatKeyInput(event) {
    this.setData({ chatKeyValue: event.detail.value });
  },

  noop() {},

  async saveChatKey() {
    const provider = this.data.chatProviders[this.data.chatProviderIndex].id;
    const apiKey = String(this.data.chatKeyValue || '').trim();
    if (!apiKey || this.data.savingChatKey) {
      return;
    }
    this.setData({ savingChatKey: true });
    try {
      const result = await api.saveChatKey(provider, apiKey);
      if (!result || result.ok === false) {
        throw new Error('save chat key failed');
      }
      this.setData({
        chatQuotaText: '不计额度',
        chatKeyText: '已配置',
        chatKeyValue: '',
        chatKeyEditorVisible: false
      });
      wx.showToast({ title: '已保存', icon: 'success' });
    } catch (error) {
      wx.showToast({ title: '保存失败，请重试', icon: 'none' });
    } finally {
      this.setData({ savingChatKey: false });
    }
  },

  async deleteChatKey() {
    if (this.data.savingChatKey) {
      return;
    }
    this.setData({ savingChatKey: true });
    try {
      const result = await api.deleteChatKey();
      if (!result || result.ok === false) {
        throw new Error('delete chat key failed');
      }
      this.setData({
        chatQuotaText: this.data.accountType === 'admin'
          ? '不限额度'
          : `${Number((this.data.quota && this.data.quota.remaining) || 0)} / ${Number((this.data.quota && this.data.quota.limit) || 0)}`,
        chatKeyText: '未配置',
        chatKeyValue: '',
        chatKeyEditorVisible: false
      });
      wx.showToast({ title: '已删除', icon: 'success' });
    } catch (error) {
      wx.showToast({ title: '删除失败，请重试', icon: 'none' });
    } finally {
      this.setData({ savingChatKey: false });
    }
  },

  // 复制分享链接/文案到剪贴板
  copyLink() {
    share.copyShareLink()
      .then(() => {
        wx.showToast({ title: '已复制', icon: 'success' });
      })
      .catch(() => {
        wx.showToast({ title: '复制失败，请重试', icon: 'none' });
      });
  },

  // 分享给好友
  onShareAppMessage() {
    return share.getShareMessage();
  },

  // 分享到朋友圈
  onShareTimeline() {
    return share.getShareMessage();
  }
});
