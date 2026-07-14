const state = {
  contacts: [],
  bookings: [],
  externalEvents: [],
  googleCalendar: { connected: false, last_sync: "" },
  selectedDate: toISODate(new Date()),
  currentMonth: startOfMonth(new Date()),
  priorityContactIds: [],
};

const calendarGrid = document.querySelector("#calendarGrid");
const monthTitle = document.querySelector("#monthTitle");
const selectedDateLabel = document.querySelector("#selectedDateLabel");
const bookingForm = document.querySelector("#bookingForm");
const contactForm = document.querySelector("#contactForm");
const contactSelect = document.querySelector("#contactSelect");
const priorityContacts = document.querySelector("#priorityContacts");
const contactList = document.querySelector("#contactList");
const dayBookings = document.querySelector("#dayBookings");
const dayTitle = document.querySelector("#dayTitle");
const overviewList = document.querySelector("#overviewList");
const toast = document.querySelector("#toast");
const googleCalendarForm = document.querySelector("#googleCalendarForm");

googleCalendarForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = googleCalendarForm.querySelector("button");
  button.disabled = true;
  button.textContent = "Koppelen…";
  try {
    const payload = Object.fromEntries(new FormData(googleCalendarForm));
    const result = await api("/api/google-calendar/configure", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    googleCalendarForm.reset();
    await loadState();
    showToast(`${result.events} Google-afspraken gesynchroniseerd.`);
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "Koppelen";
  }
});

document.querySelector("#syncGoogleCalendar").addEventListener("click", async () => {
  try {
    const result = await api("/api/google-calendar/sync", { method: "POST" });
    await loadState();
    showToast(`${result.events} Google-afspraken bijgewerkt.`);
  } catch (error) {
    showToast(error.message);
  }
});

document.querySelector("#disconnectGoogleCalendar").addEventListener("click", async () => {
  if (!window.confirm("Google Agenda loskoppelen en de ingelezen afspraken verwijderen?")) return;
  try {
    await api("/api/google-calendar", { method: "DELETE" });
    await loadState();
    showToast("Google Agenda losgekoppeld.");
  } catch (error) {
    showToast(error.message);
  }
});

document.querySelector("#cancelDateButton").addEventListener("click", cancelSelectedDate);
document.querySelector("#deleteDateButton").addEventListener("click", deleteSelectedDate);

document.querySelector("#contactImportButton").addEventListener("click", () => {
  document.querySelector("#contactImportFile").click();
});

document.querySelector("#contactExportButton").addEventListener("click", () => {
  window.location.href = "/api/contacts/export-csv";
  showToast("Contactexport gestart.");
});

document.querySelector("#contactImportFile").addEventListener("change", async (event) => {
  const [file] = event.target.files;
  if (!file) return;
  try {
    const result = await api("/api/contacts/import-csv", {
      method: "POST",
      body: JSON.stringify({ csv: await file.text() }),
    });
    await loadState();
    showToast(`${result.imported} contacten geïmporteerd${result.skipped ? `, ${result.skipped} overgeslagen` : ""}.`);
  } catch (error) {
    showToast(error.message);
  } finally {
    event.target.value = "";
  }
});

document.querySelector("#previousMonth").addEventListener("click", () => {
  state.currentMonth = addMonths(state.currentMonth, -1);
  render();
});

document.querySelector("#nextMonth").addEventListener("click", () => {
  state.currentMonth = addMonths(state.currentMonth, 1);
  render();
});

document.querySelector("#todayButton").addEventListener("click", () => {
  const today = new Date();
  state.selectedDate = toISODate(today);
  state.currentMonth = startOfMonth(today);
  document.querySelector("#bookingDate").value = state.selectedDate;
  render();
});

document.querySelector("#exportButton").addEventListener("click", () => {
  window.location.href = "/api/database/export";
  showToast("Export gestart.");
});

document.querySelector("#importButton").addEventListener("click", () => {
  document.querySelector("#importFile").click();
});

document.querySelector("#logoutButton").addEventListener("click", async () => {
  try {
    await api("/api/logout", { method: "POST" });
  } finally {
    window.location.href = "/login";
  }
});

document.querySelector("#importFile").addEventListener("change", async (event) => {
  const [file] = event.target.files;
  if (!file) return;

  const confirmed = window.confirm("Import vervangt de huidige database. Doorgaan?");
  if (!confirmed) {
    event.target.value = "";
    return;
  }

  try {
    const payload = JSON.parse(await file.text());
    const result = await api("/api/database/import", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    await loadState();
    showToast(`${result.contacts} contacten en ${result.bookings} boekingen geïmporteerd.`);
  } catch (error) {
    showToast(error.message);
  } finally {
    event.target.value = "";
  }
});

bookingForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const payload = Object.fromEntries(new FormData(bookingForm));
  payload.contact_ids = state.priorityContactIds;

  try {
    await api("/api/bookings", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    bookingForm.reset();
    state.priorityContactIds = [];
    state.selectedDate = payload.date;
    document.querySelector("#bookingDate").value = state.selectedDate;
    await loadState();
    showToast("Boeking toegevoegd.");
  } catch (error) {
    showToast(error.message);
  }
});

contactForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const payload = Object.fromEntries(new FormData(contactForm));

  try {
    const contact = await api("/api/contacts", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    contactForm.reset();
    await loadState();
    contactSelect.value = String(contact.id);
    renderPriorityPicker();
    showToast("Contact toegevoegd.");
  } catch (error) {
    showToast(error.message);
  }
});

async function loadState() {
  const payload = await api("/api/state");
  state.contacts = payload.contacts;
  state.bookings = payload.bookings;
  state.externalEvents = payload.external_events || [];
  state.googleCalendar = payload.google_calendar || { connected: false, last_sync: "" };
  render();
}

async function api(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const payload = await response.json();
  if (response.status === 401) {
    window.location.href = "/login";
  }
  if (!response.ok) {
    throw new Error(payload.error || "Er ging iets mis.");
  }
  return payload;
}

function render() {
  renderSummary();
  renderGoogleCalendar();
  renderMonthControls();
  renderCalendar();
  renderContactSelect();
  renderContacts();
  renderDayBookings();
  renderDateActions();
  renderOverview();
}

function renderGoogleCalendar() {
  const connected = state.googleCalendar.connected;
  googleCalendarForm.hidden = connected;
  document.querySelector("#googleCalendarActions").hidden = !connected;
  const status = document.querySelector("#googleCalendarStatus");
  if (!connected) {
    status.textContent = "Nog niet gekoppeld. Voeg afspraken uit Google toe aan deze kalender.";
    return;
  }
  const total = state.externalEvents.length;
  const synced = state.googleCalendar.last_sync ? formatDateTime(state.googleCalendar.last_sync) : "onbekend";
  status.textContent = `Gekoppeld · ${total} afspraken · laatst bijgewerkt ${synced}`;
}

function renderSummary() {
  document.querySelector("#summaryTotal").textContent = state.bookings.length;
  document.querySelector("#summaryPending").textContent = state.bookings.filter((booking) => booking.status === "pending").length;
  document.querySelector("#summaryYes").textContent = state.bookings.filter((booking) => booking.status === "yes").length;
  document.querySelector("#summaryAction").textContent = state.bookings.filter((booking) => booking.status === "no").length;
}

function renderDateActions() {
  const bookings = bookingsForDate(state.selectedDate);
  const cancelButton = document.querySelector("#cancelDateButton");
  const deleteButton = document.querySelector("#deleteDateButton");
  const allCancelled = bookings.length > 0 && bookings.every((booking) => booking.status === "cancelled");
  cancelButton.disabled = !bookings.length || allCancelled;
  cancelButton.textContent = allCancelled ? "Datum geannuleerd" : "Datum annuleren";
  deleteButton.disabled = !bookings.length;
}

function renderMonthControls() {
  monthTitle.textContent = new Intl.DateTimeFormat("nl-BE", {
    month: "long",
    year: "numeric",
  }).format(state.currentMonth);

  selectedDateLabel.textContent = formatLongDate(state.selectedDate);
  dayTitle.textContent = formatShortDate(state.selectedDate);
  document.querySelector("#bookingDate").value = state.selectedDate;
}

function renderCalendar() {
  calendarGrid.replaceChildren();

  const first = startOfMonth(state.currentMonth);
  const start = mondayStart(first);
  const today = toISODate(new Date());

  for (let index = 0; index < 42; index += 1) {
    const date = addDays(start, index);
    const iso = toISODate(date);
    const bookings = bookingsForDate(iso);
    const externalEvents = externalEventsForDate(iso);
    const status = statusForBookings(bookings);
    const cell = document.createElement("button");
    cell.type = "button";
    cell.className = [
      "day-cell",
      date.getMonth() === state.currentMonth.getMonth() ? "" : "outside",
      iso === state.selectedDate ? "selected" : "",
      iso === today ? "today" : "",
      status ? `status-${status}` : "",
    ]
      .filter(Boolean)
      .join(" ");
    cell.setAttribute("aria-label", formatLongDate(iso));
    cell.addEventListener("click", () => {
      state.selectedDate = iso;
      if (date.getMonth() !== state.currentMonth.getMonth()) {
        state.currentMonth = startOfMonth(date);
      }
      document.querySelector("#bookingDate").value = iso;
      render();
    });

    const number = document.createElement("span");
    number.className = "day-number";
    number.textContent = String(date.getDate());
    cell.append(number);

    if (bookings.length || externalEvents.length) {
      const list = document.createElement("span");
      list.className = "day-items";
      const dayEntries = [
        ...bookings.map((booking) => ({ title: booking.project, conflict: booking.has_conflict, google: false })),
        ...externalEvents.map((event) => ({ title: event.title, conflict: false, google: true })),
      ];
      dayEntries.slice(0, 3).forEach((entry) => {
        const item = document.createElement("span");
        item.className = `day-item ${entry.conflict ? "conflict" : ""} ${entry.google ? "google-event" : ""}`;
        item.textContent = entry.title;
        list.append(item);
      });
      if (dayEntries.length > 3) {
        const more = document.createElement("span");
        more.className = "day-item";
        more.textContent = `+${dayEntries.length - 3}`;
        list.append(more);
      }
      cell.append(list);
    }

    calendarGrid.append(cell);
  }
}

function renderContactSelect() {
  const currentContact = contactSelect.value;
  contactSelect.replaceChildren();
  priorityContacts.replaceChildren();

  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = state.contacts.length ? "Kies contact" : "Voeg eerst een contact toe";
  contactSelect.append(placeholder);

  state.contacts.forEach((contact) => {
    const option = document.createElement("option");
    option.value = String(contact.id);
    option.textContent = [contact.name, contact.email || contact.phone].filter(Boolean).join(" — ");
    contactSelect.append(option);
  });
  if (state.contacts.some((contact) => String(contact.id) === currentContact)) {
    contactSelect.value = currentContact;
  }
  renderPriorityPicker();
}

function renderPriorityPicker() {
  priorityContacts.replaceChildren();
  const primaryId = Number(contactSelect.value || 0);
  const availableContacts = state.contacts.filter((contact) => contact.id !== primaryId);

  if (!availableContacts.length) {
    priorityContacts.append(emptyState(state.contacts.length ? "Voeg nog een contact toe voor een reservelijst." : "Voeg eerst contacten toe."));
    return;
  }

  const selectedContacts = state.priorityContactIds
    .map((id) => state.contacts.find((contact) => contact.id === id))
    .filter((contact) => contact && contact.id !== primaryId);
  const unselectedContacts = availableContacts.filter((contact) => !state.priorityContactIds.includes(contact.id));

  [...selectedContacts, ...unselectedContacts].forEach((contact) => {
    const position = state.priorityContactIds.indexOf(contact.id);
    const selected = position >= 0;
    const row = document.createElement("div");
    row.className = `priority-option ${selected ? "selected" : ""}`;

    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "priority-toggle";
    toggle.setAttribute("aria-pressed", String(selected));
    toggle.innerHTML = `<span class="priority-check">${selected ? "✓" : "+"}</span><span class="priority-name"></span>`;
    toggle.querySelector(".priority-name").textContent = contact.name;
    toggle.addEventListener("click", () => togglePriorityContact(contact.id));
    row.append(toggle);

    if (selected) {
      const order = document.createElement("span");
      order.className = "priority-number";
      order.textContent = `reserve ${position + 1}`;
      const controls = document.createElement("span");
      controls.className = "priority-controls";
      controls.append(
        priorityMoveButton("↑", "Omhoog", contact.id, -1, position === 0),
        priorityMoveButton("↓", "Omlaag", contact.id, 1, position === state.priorityContactIds.length - 1),
      );
      row.append(order, controls);
    }
    priorityContacts.append(row);
  });
}

function togglePriorityContact(contactId) {
  if (state.priorityContactIds.includes(contactId)) {
    state.priorityContactIds = state.priorityContactIds.filter((id) => id !== contactId);
  } else {
    state.priorityContactIds.push(contactId);
  }
  renderPriorityPicker();
}

function priorityMoveButton(text, label, contactId, direction, disabled) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "priority-move";
  button.textContent = text;
  button.title = label;
  button.setAttribute("aria-label", label);
  button.disabled = disabled;
  button.addEventListener("click", () => {
    const index = state.priorityContactIds.indexOf(contactId);
    const target = index + direction;
    [state.priorityContactIds[index], state.priorityContactIds[target]] = [
      state.priorityContactIds[target],
      state.priorityContactIds[index],
    ];
    renderPriorityPicker();
  });
  return button;
}

contactSelect.addEventListener("change", () => {
  state.priorityContactIds = state.priorityContactIds.filter((id) => String(id) !== contactSelect.value);
  renderPriorityPicker();
});

function renderContacts() {
  contactList.replaceChildren();

  if (!state.contacts.length) {
    contactList.append(emptyState("Nog geen contacten."));
    return;
  }

  state.contacts.forEach((contact) => {
    const card = document.createElement("article");
    card.className = "contact-card";
    card.innerHTML = `
      <div class="contact-top">
        <div>
          <p class="contact-title"></p>
          <p class="contact-meta"></p>
        </div>
        <div class="contact-actions">
          <button class="soft-button edit-contact" type="button">Bewerken</button>
          <button class="danger-button delete-contact" type="button">Verwijderen</button>
        </div>
      </div>
      <form class="contact-edit-form" hidden>
        <label>Naam<input name="name" required></label>
        <label>E-mail<input name="email" type="email"></label>
        <label>Telefoonnummer<input name="phone"></label>
        <div class="contact-edit-actions">
          <button class="primary-button" type="submit">Opslaan</button>
          <button class="soft-button cancel-edit" type="button">Annuleren</button>
        </div>
      </form>
    `;
    card.querySelector(".contact-title").textContent = contact.name;
    card.querySelector(".contact-meta").textContent = [contact.email, contact.phone]
      .filter(Boolean)
      .join(" · ");
    const editForm = card.querySelector(".contact-edit-form");
    editForm.elements.name.value = contact.name;
    editForm.elements.email.value = contact.email;
    editForm.elements.phone.value = contact.phone;
    card.querySelector(".edit-contact").addEventListener("click", () => {
      editForm.hidden = false;
      card.querySelector(".contact-top").hidden = true;
      editForm.elements.name.focus();
    });
    card.querySelector(".cancel-edit").addEventListener("click", () => {
      editForm.hidden = true;
      card.querySelector(".contact-top").hidden = false;
    });
    editForm.addEventListener("submit", (event) => updateContact(event, contact.id));
    card.querySelector(".delete-contact").addEventListener("click", () => deleteContact(contact.id));
    contactList.append(card);
  });
}

async function updateContact(event, contactId) {
  event.preventDefault();
  const payload = Object.fromEntries(new FormData(event.currentTarget));
  try {
    await api(`/api/contacts/${contactId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    await loadState();
    showToast("Contact bijgewerkt.");
  } catch (error) {
    showToast(error.message);
  }
}

function renderDayBookings() {
  dayBookings.replaceChildren();
  const bookings = bookingsForDate(state.selectedDate);
  const externalEvents = externalEventsForDate(state.selectedDate);

  if (!bookings.length && !externalEvents.length) {
    dayBookings.append(emptyState("Geen boekingen op deze datum."));
    return;
  }

  bookings.forEach((booking) => {
    const card = document.createElement("article");
    card.className = "booking-card";

    const statusLabel = statusText(booking.status);
    const time = [booking.start_time, booking.end_time].filter(Boolean).join(" - ");
    const sent = booking.sent_at ? `Verstuurd: ${formatDateTime(booking.sent_at)}` : "Nog niet verstuurd";

    card.innerHTML = `
      <div class="booking-top">
        <div>
          <p class="booking-title"></p>
          <p class="booking-meta"></p>
        </div>
        <div>
          <span class="status-pill ${booking.status}">${statusLabel}</span>
        </div>
      </div>
      <p class="booking-description"></p>
      <div class="candidate-list" aria-label="Prioriteitenlijst"></div>
      <div class="booking-actions">
        <button class="soft-button send-mail" type="button">Mail versturen</button>
        <button class="whatsapp-button send-whatsapp" type="button">WhatsApp</button>
        <button class="danger-button delete-booking" type="button">Verwijderen</button>
      </div>
    `;

    card.querySelector(".booking-title").textContent = booking.project;
    card.querySelector(".booking-meta").textContent = [
      booking.location,
      time,
      booking.contact_name,
      sent,
    ]
      .filter(Boolean)
      .join(" · ");
    card.querySelector(".booking-description").textContent =
      booking.description || "Geen beschrijving.";

    renderCandidates(card.querySelector(".candidate-list"), booking);

    if (booking.has_conflict) {
      const conflict = document.createElement("span");
      conflict.className = "conflict-pill";
      conflict.textContent = "Dubbel";
      card.querySelector(".booking-top > div:last-child").append(conflict);
    }

    card.querySelector(".send-mail").addEventListener("click", () => sendMail(booking.id));
    card.querySelector(".send-whatsapp").addEventListener("click", () => sendWhatsApp(booking.id));
    card.querySelector(".send-mail").disabled = booking.status === "cancelled";
    card.querySelector(".send-whatsapp").disabled = booking.status === "cancelled";
    card.querySelector(".delete-booking").addEventListener("click", () => deleteBooking(booking.id));
    dayBookings.append(card);
  });

  externalEvents.forEach((event) => {
    const card = document.createElement("article");
    card.className = "booking-card external-event-card";
    const time = event.all_day
      ? "Hele dag"
      : [event.start_time, event.end_time].filter(Boolean).join(" - ");
    card.innerHTML = `
      <div class="booking-top">
        <div>
          <p class="booking-title"></p>
          <p class="booking-meta"></p>
        </div>
        <span class="google-pill">Google</span>
      </div>
      <p class="booking-description"></p>
    `;
    card.querySelector(".booking-title").textContent = event.title;
    card.querySelector(".booking-meta").textContent = [time, event.location].filter(Boolean).join(" · ");
    card.querySelector(".booking-description").textContent = event.description || "Externe agenda-afspraak.";
    dayBookings.append(card);
  });
}

function renderCandidates(container, booking) {
  const candidates = booking.candidates || [];
  if (candidates.length <= 1) return;

  const title = document.createElement("p");
  title.className = "candidate-title";
  title.textContent = "Prioriteitenlijst";
  container.append(title);

  const currentIndex = candidates.findIndex((candidate) => candidate.contact_id === booking.contact_id);
  const suggested = booking.status === "no"
    ? candidates.slice(currentIndex + 1).find((candidate) => candidate.status !== "no")
    : null;

  candidates.forEach((candidate) => {
    const row = document.createElement("div");
    row.className = `candidate-row ${suggested?.id === candidate.id ? "suggested" : ""}`;

    const label = document.createElement("span");
    label.textContent = `${candidate.priority}. ${candidate.contact_name}`;
    const status = document.createElement("span");
    status.className = `candidate-status ${candidate.status}`;
    status.textContent = candidate.contact_id === booking.contact_id
      ? statusText(booking.status)
      : candidateStatusText(candidate.status);
    row.append(label, status);

    if (booking.status !== "cancelled" && candidate.contact_id !== booking.contact_id && candidate.status !== "no") {
      const button = document.createElement("button");
      button.className = suggested?.id === candidate.id ? "primary-button" : "soft-button";
      button.type = "button";
      button.textContent = suggested?.id === candidate.id ? "Volgende aanduiden" : "Aanduiden";
      button.addEventListener("click", () => activateCandidate(booking.id, candidate.id));
      row.append(button);
    }
    container.append(row);
  });
}

function candidateStatusText(status) {
  if (status === "waiting") return "Reserve";
  return statusText(status);
}

function renderOverview() {
  overviewList.replaceChildren();

  if (!state.bookings.length) {
    overviewList.append(emptyState("Nog geen datums in de agenda."));
    return;
  }

  const table = document.createElement("div");
  table.className = "overview-table";
  table.innerHTML = `
    <div class="overview-row overview-head">
      <span>Datum</span>
      <span>Tijd</span>
      <span>Persoon</span>
      <span>Project</span>
      <span>Locatie</span>
      <span>Status</span>
      <span>Actie</span>
    </div>
  `;

  state.bookings.forEach((booking) => {
    const row = document.createElement("div");
    row.className = "overview-row";
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    row.setAttribute("aria-label", `Open ${booking.project} op ${booking.date}`);
    row.addEventListener("click", () => {
      state.selectedDate = booking.date;
      state.currentMonth = startOfMonth(new Date(`${booking.date}T12:00:00`));
      render();
    });
    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        row.click();
      }
    });

    const date = document.createElement("span");
    date.textContent = formatShortDate(booking.date);

    const time = document.createElement("span");
    time.textContent = [booking.start_time, booking.end_time].filter(Boolean).join(" - ") || "-";

    const person = document.createElement("span");
    person.textContent = booking.contact_name;

    const project = document.createElement("span");
    project.textContent = booking.project;

    const location = document.createElement("span");
    location.textContent = booking.location;

    const status = document.createElement("span");
    status.innerHTML = `<span class="status-pill ${booking.status}">${statusText(booking.status)}</span>`;
    if (booking.has_conflict) {
      status.insertAdjacentHTML("beforeend", '<span class="conflict-pill">Dubbel</span>');
    }

    const action = document.createElement("span");
    const confirmButton = document.createElement("button");
    confirmButton.className = "soft-button confirm-project";
    confirmButton.type = "button";
    confirmButton.textContent = "Bevestig";
    confirmButton.disabled = booking.status === "cancelled";
    confirmButton.addEventListener("click", (event) => {
      event.stopPropagation();
      confirmProject(booking.id);
    });
    action.append(confirmButton);

    row.append(date, time, person, project, location, status, action);
    table.append(row);
  });

  overviewList.append(table);
}

async function sendMail(bookingId) {
  try {
    const result = await api(`/api/bookings/${bookingId}/send-email`, { method: "POST" });
    await loadState();
    showToast(result.message);
    if (result.mode === "mailto") {
      window.location.href = result.mailto;
    }
  } catch (error) {
    showToast(error.message);
  }
}

async function sendWhatsApp(bookingId) {
  try {
    const result = await api(`/api/bookings/${bookingId}/send-whatsapp`, { method: "POST" });
    await loadState();
    showToast(result.message);
    window.open(result.url, "_blank", "noopener,noreferrer");
  } catch (error) {
    showToast(error.message);
  }
}

async function activateCandidate(bookingId, candidateId) {
  try {
    await api(`/api/bookings/${bookingId}/candidates/${candidateId}/activate`, { method: "POST" });
    await loadState();
    showToast("Volgende contact aangeduid. Je kunt nu mailen of WhatsAppen.");
  } catch (error) {
    showToast(error.message);
  }
}

async function confirmProject(bookingId) {
  try {
    const result = await api(`/api/bookings/${bookingId}/confirm-project`, { method: "POST" });
    showToast(result.message);
    if (result.mode === "mailto") {
      window.location.href = result.mailto;
    }
  } catch (error) {
    showToast(error.message);
  }
}

async function deleteBooking(bookingId) {
  try {
    await api(`/api/bookings/${bookingId}`, { method: "DELETE" });
    await loadState();
    showToast("Boeking verwijderd.");
  } catch (error) {
    showToast(error.message);
  }
}

async function cancelSelectedDate() {
  const dateLabel = formatLongDate(state.selectedDate);
  if (!window.confirm(`Alle boekingen op ${dateLabel} annuleren? Ze blijven zichtbaar.`)) return;
  try {
    const result = await api(`/api/dates/${state.selectedDate}/cancel`, { method: "POST" });
    await loadState();
    showToast(`${result.bookings} boeking(en) geannuleerd.`);
  } catch (error) {
    showToast(error.message);
  }
}

async function deleteSelectedDate() {
  const dateLabel = formatLongDate(state.selectedDate);
  if (!window.confirm(`Alle boekingen op ${dateLabel} definitief verwijderen?`)) return;
  try {
    const result = await api(`/api/dates/${state.selectedDate}`, { method: "DELETE" });
    await loadState();
    showToast(`${result.bookings} boeking(en) verwijderd.`);
  } catch (error) {
    showToast(error.message);
  }
}

async function deleteContact(contactId) {
  try {
    await api(`/api/contacts/${contactId}`, { method: "DELETE" });
    await loadState();
    showToast("Contact verwijderd.");
  } catch (error) {
    showToast(error.message);
  }
}

function bookingsForDate(isoDate) {
  return state.bookings.filter((booking) => booking.date === isoDate);
}

function externalEventsForDate(isoDate) {
  return state.externalEvents.filter((event) => {
    if (event.all_day) return event.start_date <= isoDate && isoDate < event.end_date;
    return event.start_date <= isoDate && isoDate <= event.end_date;
  });
}

function statusForBookings(bookings) {
  if (!bookings.length) return "";
  if (bookings.every((booking) => booking.status === "cancelled")) return "cancelled";
  if (bookings.some((booking) => booking.status === "no")) return "no";
  if (bookings.some((booking) => booking.status === "pending")) return "pending";
  if (bookings.some((booking) => booking.status === "yes")) return "yes";
  return "";
}

function statusText(status) {
  if (status === "cancelled") return "Geannuleerd";
  if (status === "yes") return "Ja";
  if (status === "no") return "Nee";
  return "Wacht";
}

function emptyState(text) {
  const element = document.createElement("div");
  element.className = "empty-state";
  element.textContent = text;
  return element;
}

function showToast(message) {
  toast.textContent = message;
  toast.classList.add("visible");
  clearTimeout(showToast.timeout);
  showToast.timeout = setTimeout(() => {
    toast.classList.remove("visible");
  }, 2800);
}

function startOfMonth(date) {
  return new Date(date.getFullYear(), date.getMonth(), 1);
}

function addMonths(date, amount) {
  return new Date(date.getFullYear(), date.getMonth() + amount, 1);
}

function addDays(date, amount) {
  const next = new Date(date);
  next.setDate(next.getDate() + amount);
  return next;
}

function mondayStart(date) {
  const day = date.getDay() || 7;
  return addDays(date, 1 - day);
}

function toISODate(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function formatLongDate(isoDate) {
  return new Intl.DateTimeFormat("nl-BE", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(new Date(`${isoDate}T12:00:00`));
}

function formatShortDate(isoDate) {
  return new Intl.DateTimeFormat("nl-BE", {
    day: "numeric",
    month: "long",
  }).format(new Date(`${isoDate}T12:00:00`));
}

function formatDateTime(value) {
  return new Intl.DateTimeFormat("nl-BE", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

loadState().catch((error) => showToast(error.message));
