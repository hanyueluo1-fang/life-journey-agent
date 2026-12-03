const app = getApp();
const { normalizeSettings } = require('../../lib/cycle');
const { SPORT_CATALOG } = require('../../lib/sports');
const { addDays, formatDate, toDate } = require('../../lib/date');
const share = require('../../utils/share');

Page({
  data: {
    form: {
      lastPeriodStart: '',
      avgCycleDays: 28,
      avgPeriodDays: 5,
      remindBeforeDays: 3,
      reminderTime: '21:00',
      silentMode: true,
      quietStart: '22:30',
      quietEnd: '07:30',
      sportsPreference: []
    },
    sportCatalog: SPORT_CATALOG,
    sportsPreferenceMap: {},
    isEdit: false,
    // 编辑模式下要展示的单个分区：'cycle' | 'reminder' | 'sports'；首次模式忽略
    editSection: '',
    // 老用户冷启动落到 setup 时会 reLaunch 到记录页，这期间用遮罩盖住表单闪烁
    redirecting: false,
    saving: false
  },

  onShow() {
    share.enableShareMenu();
  },

  async onLoad(query) {
    const rawSection = (query && query.section) || '';
    const editSection = ['cycle', 'reminder', 'sports'].indexOf(rawSection) > -1 ? rawSection : '';
    // 进页面先亮遮罩，盖住 bootstrap 等待期和可能的 reLaunch 跳转，避免表单一闪
    this.setData({ redirecting: true });
    const result = await app.bootstrap();
    const settings = result && result.settings;
    if (settings && settings.lastPeriodStart) {
      // 已完成首次设置：
      //  - 从"我的"点具体分区进来（带合法 ?section=）→ 停在对应编辑分区
      //  - 作为启动首页进来（无 section 或非法 section）→ 直接去记录页，
      //    不再落在"编辑周期"；遮罩持续到跳转完成
      if (!editSection) {
        wx.reLaunch({ url: '/pages/record/index' });
        return;
      }
      const normalized = normalizeSettings(settings);
      this.setData({
        form: normalized,
        sportsPreferenceMap: this.buildSportsPreferenceMap(normalized.sportsPreference),
        isEdit: true,
        editSection,
        redirecting: false
      });
      wx.setNavigationBarTitle({
        title: this.buildTitle(editSection)
      });
    } else if (settings) {
      // 首次进入也把默认 sportsPreference 带进 form
      const normalized = normalizeSettings(settings);
      this.setData({
        'form.sportsPreference': normalized.sportsPreference,
        sportsPreferenceMap: this.buildSportsPreferenceMap(normalized.sportsPreference),
        redirecting: false
      });
    } else {
      this.setData({
        sportsPreferenceMap: this.buildSportsPreferenceMap(this.data.form.sportsPreference),
        redirecting: false
      });
    }
  },

  buildSportsPreferenceMap(list = []) {
    return (Array.isArray(list) ? list : []).reduce((acc, type) => {
      acc[type] = true;
      return acc;
    }, {});
  },

  buildTitle(section) {
    if (section === 'reminder') return '编辑提醒';
    if (section === 'sports') return '编辑我的运动';
    return '编辑周期';
  },

  onInput(event) {
    const field = event.currentTarget.dataset.field;
    const value = event.detail.value;
    this.setData({
      [`form.${field}`]: value
    });
  },

  onDateChange(event) {
    this.setData({
      'form.lastPeriodStart': event.detail.value
    });
  },

  onTimeChange(event) {
    this.setData({
      'form.reminderTime': event.detail.value
    });
  },

  toggleSilent() {
    this.setData({
      'form.silentMode': !this.data.form.silentMode
    });
  },

  toggleReminder() {
    const current = Number(this.data.form.remindBeforeDays) || 3;
    const next = current >= 3 ? 1 : current + 1;
    this.setData({
      'form.remindBeforeDays': next
    });
  },

  toggleSportPref(event) {
    const type = event.currentTarget.dataset.type;
    if (!type) {
      return;
    }
    const current = Array.isArray(this.data.form.sportsPreference)
      ? this.data.form.sportsPreference.slice()
      : [];
    const idx = current.indexOf(type);
    if (idx > -1) {
      current.splice(idx, 1);
    } else {
      current.push(type);
    }
    this.setData({
      'form.sportsPreference': current,
      sportsPreferenceMap: this.buildSportsPreferenceMap(current)
    });
  },

  async submit() {
    if (this.data.saving) {
      return;
    }
    const form = this.data.form;
    const isEdit = this.data.isEdit;
    const editSection = this.data.editSection;
    const lastPeriodStart = form.lastPeriodStart;
    const avgCycleDays = Number(form.avgCycleDays);
    const avgPeriodDays = Number(form.avgPeriodDays);
    const reminderTime = form.reminderTime;

    const missing = [];
    // 编辑模式下不再校验/写入"上次经期开始日期"，交由记录页管理真实经期
    if (!isEdit) {
      if (!lastPeriodStart || !/^\d{4}-\d{2}-\d{2}$/.test(lastPeriodStart)) {
        missing.push('上次经期开始日期');
      } else {
        const todayKey = formatDate(new Date());
        if (lastPeriodStart > todayKey) {
          wx.showToast({ title: '开始日期不能选未来', icon: 'none' });
          return;
        }
      }
    }
    // 只对当前可见分区做校验；首次模式（非编辑）保持整表校验
    const needCycle = !isEdit || editSection === 'cycle';
    const needReminder = !isEdit || editSection === 'reminder';
    if (needCycle) {
      if (!avgCycleDays || avgCycleDays < 15 || avgCycleDays > 60) {
        missing.push('平均周期');
      }
      if (!avgPeriodDays || avgPeriodDays < 1 || avgPeriodDays > 15) {
        missing.push('平均经期');
      }
    }
    if (needReminder) {
      if (!reminderTime || !/^\d{2}:\d{2}$/.test(reminderTime)) {
        missing.push('提醒时间');
      }
    }
    if (missing.length) {
      wx.showToast({
        title: missing.length === 1 && missing[0] === '上次经期开始日期'
          ? '请选择上次经期开始日期'
          : `请填写：${missing.join('、')}`,
        icon: 'none',
        duration: 2200
      });
      return;
    }

    this.setData({ saving: true });
    // 编辑模式下，只提交当前分区涉及的字段；首次模式提交完整 form
    let payload;
    if (isEdit) {
      if (editSection === 'cycle') {
        payload = { avgCycleDays, avgPeriodDays };
      } else if (editSection === 'reminder') {
        payload = {
          reminderTime,
          remindBeforeDays: Number(form.remindBeforeDays) || 3,
          silentMode: form.silentMode,
          quietStart: form.quietStart,
          quietEnd: form.quietEnd
        };
      } else if (editSection === 'sports') {
        payload = { sportsPreference: form.sportsPreference };
      } else {
        payload = {
          avgCycleDays,
          avgPeriodDays,
          reminderTime,
          remindBeforeDays: Number(form.remindBeforeDays) || 3
        };
      }
    } else {
      payload = {
        ...form,
        avgCycleDays,
        avgPeriodDays,
        remindBeforeDays: Number(form.remindBeforeDays) || 3
      };
    }
    await app.saveSettings(payload);

    // 只有首次设置才写入真实经期记录；编辑参数不动任何记录
    if (!isEdit) {
      const todayKey = formatDate(new Date());
      const endDateKey = formatDate(addDays(toDate(lastPeriodStart), avgPeriodDays - 1));
      await app.saveRecord({
        date: lastPeriodStart,
        periodPhase: 'start',
        isPeriod: true,
        isPeriodStart: true,
        isPeriodEnd: false
      });
      if (endDateKey <= todayKey && endDateKey !== lastPeriodStart) {
        await app.saveRecord({
          date: endDateKey,
          periodPhase: 'end',
          isPeriod: true,
          isPeriodStart: false,
          isPeriodEnd: true
        });
      }
    }

    if (isEdit) {
      wx.showToast({ title: '已保存', icon: 'success' });
      setTimeout(() => wx.navigateBack({ delta: 1 }), 400);
    } else {
      wx.reLaunch({
        url: '/pages/record/index'
      });
    }
    this.setData({ saving: false });
  },

  onShareAppMessage() {
    return share.getShareMessage();
  },

  onShareTimeline() {
    return share.getShareMessage();
  }
});
