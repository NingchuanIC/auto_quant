// jsdom does not perform layout. Ant Design measures resizable controls and the scrollbar of open dialogs.
if (typeof window !== 'undefined') {
  if (!window.ResizeObserver) {
    window.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    };
  }
  const getStyle = window.getComputedStyle.bind(window);
  window.getComputedStyle = (element, pseudo) =>
    pseudo === '::-webkit-scrollbar' ? document.createElement('div').style : getStyle(element, pseudo);
}
