import { createContext, useContext } from 'react';

// Общее состояние макета: сообщение о результате действия, выбранные темы, история вопросов, события, отмеченные как неважные
export const AppContext = createContext(null);

export const useApp = () => useContext(AppContext);
