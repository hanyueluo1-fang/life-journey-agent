const config = require('./utils/config');
const api = require('./utils/api');
const { computeReminder } = require('./lib/reminder');
const { formatDate } = require('./lib/date');

App({
  globalData: {
    bootstrapped: false,
    profile: null,
    settings: null
  },

  onLaunch() {
    // 开启分享能力：右上角菜单里显示「转发给好友」和「分享到朋友圈」
    // 页面侧还需要定义 onShareAppMessage / onShareTimeline，两者配合才生效
    if (typeof wx !== 'undefined' && typeof wx.showShareMenu === 'function') {
      try {
        wx.showShareMenu({
          withShareTicket: true,
          menus: ['shareAppMessage', 'shareTimeline']
        });
      } catch (error) {
        console.warn('showShareMenu failed', error);
      }
    }

    if (config.dataSource === 'cloud' || config.dataSource === 'dual') {
      if (typeof wx === 'undefined' || !wx.cloud) {
        return;
      }
      try {
        wx.cloud.init({
          traceUser: true
        });
      } catch (error) {
        console.warn('cloud init failed', error);
      }
      // 第一次启动就把 login 云函数拍热：确保 yima_users 里有档案，
      // 后续 bootstrap / saveXxx 可以直接从 cloud.getWXContext() 拿到 openid
      if (config.dataSource === 'cloud' && typeof wx.cloud.callFunction === 'function') {
        wx.cloud.callFunction({ name: 'login' })
          .then((res) => {
            if (res && res.result && res.result.openid) {
              this.globalData.openid = res.result.openid;
            }
          })
          .catch((error) => {
            console.warn('login cloud function failed', error);
          });
      }
      return;
    }

    if (config.dataSource === 'http') {
      try {
        if (wx.getStorageSync(config.storageKeys.token)) {
          return;
        }
        api.login()
          .then((result) => {
            if (result && result.openid) {
              this.globalData.openid = result.openid;
            }
          })
          .catch((error) => {
            console.warn('http login failed', error);
          });
      } catch (error) {
        console.warn('read http token failed', error);
      }
    }
  },

  async bootstrap(force = false) {
    if (this._bootstrapPromise && !force) {
      return this._bootstrapPromise;
    }

    this._bootstrapPromise = api.bootstrap()
      .then((result) => {
        this.globalData.bootstrapped = true;
        this.globalData.profile = result.user || null;
        this.globalData.settings = result.settings || null;
        try {
          wx.setStorageSync(config.storageKeys.bootstrap, result);
        } catch (error) {
          console.warn('cache bootstrap failed', error);
        }
        return result;
      })
      .catch(async (error) => {
        console.warn('bootstrap failed, fallback to cache/demo', error);
        try {
          const cached = wx.getStorageSync(config.storageKeys.bootstrap);
          if (cached) {
            this.globalData.bootstrapped = true;
            this.globalData.profile = cached.user || null;
            this.globalData.settings = cached.settings || null;
            return cached;
          }
        } catch (cacheError) {
          console.warn('read bootstrap cache failed', cacheError);
        }
        const result = await api.bootstrap(true);
        this.globalData.bootstrapped = true;
        this.globalData.profile = result.user || null;
        this.globalData.settings = result.settings || null;
        return result;
      });

    return this._bootstrapPromise;
  },

  // token 变更后丢弃旧身份的启动缓存，下一次 bootstrap 必须重新请求。
  invalidateSession() {
    this._bootstrapPromise = null;
    this.globalData.bootstrapped = false;
    this.globalData.profile = null;
    this.globalData.settings = null;
    this.globalData.openid = null;
    try {
      wx.removeStorageSync(config.storageKeys.bootstrap);
    } catch (error) {
      console.warn('clear bootstrap cache failed', error);
    }
  },

  async saveSettings(payload) {
    const result = await api.saveSettings(payload);
    const nextSettings = result.settings || payload;
    this.globalData.settings = nextSettings;
    // 让下次 bootstrap() 能读到最新设置
    this._bootstrapPromise = Promise.resolve({
      user: this.globalData.profile,
      settings: nextSettings
    });
    try {
      const cached = wx.getStorageSync(config.storageKeys.bootstrap) || {};
      wx.setStorageSync(config.storageKeys.bootstrap, {
        ...cached,
        settings: this.globalData.settings
      });
    } catch (error) {
      console.warn('cache settings failed', error);
    }
    return result;
  },

  // 检查是否需要弹「姨妈提醒」，返回 true 表示弹过了
  // 页面 onShow 时调用（比如 record 页），app 只负责计算 + 去重 + 弹窗
  async checkReminder(today) {
    try {
      // 拉一份最新的 settings + records
      const [insights] = await Promise.all([api.getInsights()]);
      const settings = insights.settings || this.globalData.settings || {};
      const records = insights.records || [];
      const result = computeReminder(settings, records, today || new Date());
      if (!result.show) {
        return false;
      }
      // 去重：同一次预测（predictedStartKey）只弹一次；如果已经弹过就跳过
      let shown = null;
      try {
        shown = wx.getStorageSync(config.storageKeys.reminderShown) || null;
      } catch (e) {
        shown = null;
      }
      if (shown && shown.predictedStartKey === result.predictedStartKey) {
        return false;
      }
      // 弹窗
      if (typeof wx !== 'undefined' && typeof wx.showModal === 'function') {
        wx.showModal({
          title: '姨妈提醒',
          content: result.message,
          showCancel: false,
          confirmText: '知道了'
        });
      }
      // 落一条 shown 记录
      try {
        wx.setStorageSync(config.storageKeys.reminderShown, {
          predictedStartKey: result.predictedStartKey,
          shownAt: formatDate(today || new Date())
        });
      } catch (e) {
        // ignore
      }
      return true;
    } catch (error) {
      console.warn('checkReminder failed', error);
      return false;
    }
  },

  async saveRecord(payload) {
    const result = await api.saveRecord(payload);
    if (payload && payload.isPeriodStart) {
      this.globalData.settings = {
        ...(this.globalData.settings || {}),
        lastPeriodStart: payload.date
      };
    }
    return result;
  },

  async resetRecords(payload) {
    const result = await api.resetRecords(payload);
    this.globalData.settings = result.settings || null;
    try {
      wx.removeStorageSync(config.storageKeys.bootstrap);
    } catch (error) {
      console.warn('clear bootstrap cache failed', error);
    }
    return result;
  },

  async getMonthData(monthKey) {
    const result = await api.getMonthData({ monthKey });
    // 写入本地缓存，供下次进页面先秒渲染
    try {
      const cache = wx.getStorageSync(config.storageKeys.monthData) || {};
      cache[result.monthKey || monthKey] = { ...result, cachedAt: Date.now() };
      wx.setStorageSync(config.storageKeys.monthData, cache);
    } catch (error) {
      console.warn('cache monthData failed', error);
    }
    return result;
  },

  // 同步读取某月的缓存数据（没有则返回 null），页面用来先渲染再等云端刷新
  getCachedMonthData(monthKey) {
    try {
      const cache = wx.getStorageSync(config.storageKeys.monthData) || {};
      return cache[monthKey] || null;
    } catch (error) {
      return null;
    }
  },

  async getInsights() {
    const result = await api.getInsights();
    try {
      wx.setStorageSync(config.storageKeys.insights, { ...result, cachedAt: Date.now() });
    } catch (error) {
      console.warn('cache insights failed', error);
    }
    return result;
  },

  // 同步读取洞察缓存（没有则返回 null）
  getCachedInsights() {
    try {
      return wx.getStorageSync(config.storageKeys.insights) || null;
    } catch (error) {
      return null;
    }
  }
});
