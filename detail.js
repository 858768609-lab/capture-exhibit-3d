const tabs = [...document.querySelectorAll('.tabs button')];
const photo = document.querySelector('.detail img');
const movie = document.querySelector('.detail video');
const title = document.querySelector('.study h2').textContent;
tabs.forEach((tab, i) => tab.addEventListener('click', () => {
  tabs.forEach(item => item.setAttribute('aria-pressed', String(item === tab)));
  photo.hidden = i === 3;
  movie.hidden = i !== 3;
  if (i === 3) {
    movie.currentTime = 0;
    movie.play().catch(() => {});
  } else {
    movie.pause();
    photo.style.left = ([-0.4, -101.5, -202.6][i]) + '%';
    photo.alt = title + tab.textContent;
  }
}));
