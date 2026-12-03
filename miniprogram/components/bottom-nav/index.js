Component({
  properties: {
    active: {
      type: String,
      value: 'record'
    }
  },

  methods: {
    jump(event) {
      const { target } = event.currentTarget.dataset;
      if (!target || target === this.properties.active) {
        return;
      }

      wx.reLaunch({
        url: `/pages/${target}/index`
      });
    }
  }
});
