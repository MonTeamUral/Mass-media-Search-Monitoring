import { createContext, useContext } from 'react';

// Общее состояние макета: сообщение о результате действия и разговоры с ассистентом
export const AppContext = createContext(null);

export const useApp = () => useContext(AppContext);
