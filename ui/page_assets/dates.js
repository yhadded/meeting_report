/* Dates the way minutes/template.py and minutes/edit.py read and write them, so the page and the Word file agree. */
(function (root) {
  "use strict";
  var MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                "November", "December"];
  var WEEKDAY = "(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\\.?,?\\s+)?";
  var DAY_MONTH_YEAR = new RegExp("^" + WEEKDAY + "(\\d{1,2})(?:st|nd|rd|th)?\\s+(?:of\\s+)?([A-Za-z]+)\\.?,?\\s+(\\d{4})$", "i");
  var MONTH_DAY_YEAR = new RegExp("^" + WEEKDAY + "([A-Za-z]+)\\.?\\s+(\\d{1,2})(?:st|nd|rd|th)?,?\\s+(\\d{4})$", "i");
  var NUMERIC_DAY_FIRST = /^(\d{1,2})[\/.-](\d{1,2})[\/.-](\d{4})$/;
  var ISO = /^(\d{4})-(\d{2})-(\d{2})$/;

  function validDate(y, m, d) {
    if (!(y >= 1 && m >= 1 && m <= 12 && d >= 1)) return false;
    var dt = new Date(0);
    dt.setUTCFullYear(y, m - 1, d);
    return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
  }

  function month(word) {
    word = String(word).toLowerCase();
    if (word.length >= 3) {
      for (var i = 0; i < MONTHS.length; i++) {
        if (MONTHS[i].toLowerCase().indexOf(word) === 0) return i + 1;
      }
    }
    return null;
  }

  function pad(n) { return (n < 10 ? "0" : "") + n; }

  function parseIso(iso) {
    var found = ISO.exec(String(iso || ""));
    if (!found) return null;
    var y = +found[1], m = +found[2], d = +found[3];
    return validDate(y, m, d) ? {y: y, m: m, d: d} : null;
  }

  /* The date as YYYY-MM-DD from what a person types, or null (the same rules as read_day in minutes/edit.py). */
  function readDay(text) {
    text = String(text == null ? "" : text).replace(/\s+/g, " ").trim();
    if (!text) return null;
    if (parseIso(text)) return text;
    var y, m, d, found = DAY_MONTH_YEAR.exec(text);
    if (found) {
      d = +found[1]; m = month(found[2]); y = +found[3];
    } else if ((found = MONTH_DAY_YEAR.exec(text))) {
      m = month(found[1]); d = +found[2]; y = +found[3];
    } else if ((found = NUMERIC_DAY_FIRST.exec(text))) {
      d = +found[1]; m = +found[2]; y = +found[3];
    } else {
      return null;
    }
    if (!m || !validDate(y, m, d)) return null;
    return String(y).padStart(4, "0") + "-" + pad(m) + "-" + pad(d);
  }

  function longDate(iso) {
    var p = parseIso(iso);
    return p ? p.d + " " + MONTHS[p.m - 1] + " " + p.y : "";
  }
  function shortDate(iso) {
    var p = parseIso(iso);
    return p ? pad(p.d) + "-" + pad(p.m) + "-" + p.y : "";
  }
  function yearOf(iso) {
    var p = parseIso(iso);
    return p ? p.y : null;
  }
  function secondTitle(iso) {
    var y = yearOf(iso);
    return y ? "Meeting Minutes " + y : "Meeting Minutes";
  }
  function footerTitle(title, iso) {
    var y = yearOf(iso);
    return y ? title + " Minutes " + y : title + " Minutes";
  }

  var api = {readDay: readDay, longDate: longDate, shortDate: shortDate, secondTitle: secondTitle, footerTitle: footerTitle};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.WPDates = api;
})(typeof window !== "undefined" ? window : this);
