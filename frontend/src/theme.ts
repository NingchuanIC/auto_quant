import type {ThemeConfig} from 'antd';

export const workbenchTheme: ThemeConfig = {
  token: {
    fontFamily: '"PingFang SC", "Hiragino Sans GB", "Heiti SC", "Microsoft YaHei", "Source Han Sans SC", "Noto Sans CJK SC", -apple-system, BlinkMacSystemFont, sans-serif',
    colorPrimary: '#08796e',
    colorPrimaryHover: '#09675f',
    colorPrimaryActive: '#075b54',
    colorInfo: '#14776f',
    colorSuccess: '#218461',
    colorWarning: '#986316',
    colorError: '#ad4b39',
    colorLink: '#14776f',
    colorText: '#173743',
    colorTextSecondary: '#526d77',
    colorTextPlaceholder: '#617b84',
    colorBorder: '#bdcfd3',
    colorBorderSecondary: '#d8e4e5',
    colorBgLayout: '#f1f6f6',
    colorBgContainer: '#ffffff',
    controlOutline: 'rgba(8, 121, 110, .16)',
    borderRadius: 8,
    controlHeight: 38,
  },
  components: {
    Button: {fontWeight: 600, defaultShadow: 'none', primaryShadow: 'none'},
    Radio: {buttonSolidCheckedBg: '#08796e', buttonSolidCheckedHoverBg: '#09675f'},
    Select: {optionSelectedBg: '#e2f3ef', optionSelectedColor: '#145b53'},
    Table: {headerBg: '#f1f6f6', rowHoverBg: '#f5faf9', headerColor: '#3e5d68'},
  },
};

export const curveStyle = {
  experiment: {stroke: '#08796e', strokeWidth: 2.5},
  control: {stroke: '#5278aa', strokeWidth: 2, strokeDasharray: '7 4'},
  benchmark: {stroke: '#a97531', strokeWidth: 2, strokeDasharray: '2 4'},
};
