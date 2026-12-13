document.addEventListener("DOMContentLoaded", function () {
  const element = document.getElementById("calendar");
  if (!element || typeof FullCalendar === "undefined") return;

  const calendar = new FullCalendar.Calendar(element, {
    initialView: "dayGridMonth",
    height: "auto",
    firstDay: 1,
    dayMaxEvents: 3,
    eventDisplay: "block",
    headerToolbar: {
      left: "prev,next today",
      center: "title",
      right: "dayGridMonth,listWeek",
    },
    events: element.dataset.eventsUrl,
    eventClick: function (info) {
      if (info.event.url) {
        info.jsEvent.preventDefault();
        window.location.assign(info.event.url);
      }
    },
    eventDidMount: function (info) {
      const props = info.event.extendedProps || {};
      const parts = [props.course, props.status, props.priority + " priority"].filter(
        Boolean
      );
      info.el.setAttribute("title", parts.join(" · "));
    },
  });

  calendar.render();
});
