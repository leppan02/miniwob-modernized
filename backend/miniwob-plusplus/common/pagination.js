function showPages(count, render) {
  const list = document.getElementById('pagination');
  list.replaceChildren();
  list.style.padding = '0';
  const buttons = [];
  function select(page) {
    buttons.forEach((button, i) => button.disabled = (i + 1 === page));
    render(page);
  }
  for (let page = 1; page <= count; page++) {
    const item = document.createElement('li');
    item.style.display = 'inline';
    const button = document.createElement('button');
    button.textContent = page;
    button.onclick = () => select(page);
    buttons.push(button);
    item.append(button);
    list.append(item);
  }
  select(1);
}
