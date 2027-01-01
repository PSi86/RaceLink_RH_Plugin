// Adds RaceLink to the extended menu of RotorHazard. At this moment the page is read, but the
// scripts of RotorHazard have not looked at the menu yet. So they treat the entry like their
// own ones: it is shown after a login only, and can be reached with the keyboard.
document.addEventListener('readystatechange', function () {
	if (document.readyState !== 'interactive') {
		return;
	}
	var menu = document.querySelector('#nav-main li.extra > ul');
	if (!menu) {
		return;
	}
	var entry = document.createElement('li');
	entry.className = 'admin-hide';
	entry.innerHTML = '<a href="/racelink/" target="_blank">RaceLink &#10132;&#xFE0E;</a>';
	// Above the first entry that opens in a new tab, otherwise at the end.
	var other = menu.querySelector('a[target="_blank"]');
	menu.insertBefore(entry, other ? other.parentNode : null);
});
