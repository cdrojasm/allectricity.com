// Registry: every app/src/tours/*.json is a tour. Adding a feature tour means adding one file here (see README.md).
const files = import.meta.glob("./*.json", { eager: true, import: "default" });

export const TOURS = Object.values(files).sort((a, b) => (a.id < b.id ? -1 : 1));
export const tourById = (id) => TOURS.find((tour) => tour.id === id);
