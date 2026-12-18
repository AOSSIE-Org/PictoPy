import React, { ReactElement } from 'react';
import { render, RenderOptions } from '@testing-library/react';
import { Provider } from 'react-redux';
import { ThemeProvider } from '@/contexts/ThemeContext';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, InitialEntry } from 'react-router';
import { configureStore, EnhancedStore, UnknownAction } from '@reduxjs/toolkit';
import { rootReducer, RootState } from '@/app/store';

type TestStore = EnhancedStore<RootState, UnknownAction>;

interface CustomRenderOptions extends Omit<RenderOptions, 'wrapper'> {
  preloadedState?: Partial<RootState>;
  store?: TestStore;
  initialRoutes?: InitialEntry[];
}

const AllTheProviders = ({
  children,
  store,
  queryClient,
  initialRoutes = ['/'],
}: {
  children: React.ReactNode;
  store: TestStore;
  queryClient: QueryClient;
  initialRoutes?: InitialEntry[];
}) => {
  return (
    <Provider store={store}>
      <ThemeProvider>
        <QueryClientProvider client={queryClient}>
          <MemoryRouter initialEntries={initialRoutes}>{children}</MemoryRouter>
        </QueryClientProvider>
      </ThemeProvider>
    </Provider>
  );
};

const customRender = (ui: ReactElement, options?: CustomRenderOptions) => {
  const { store, initialRoutes, preloadedState, ...renderOptions } =
    options || {};

  if (store && preloadedState) {
    console.warn(
      'test-utils: Both store and preloadedState were provided. preloadedState will be ignored.',
    );
  }

  const testStore: TestStore =
    store ??
    configureStore({
      reducer: rootReducer,
      preloadedState,
    });

  const testQueryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        gcTime: Infinity,
        staleTime: Infinity,
        networkMode: 'always',
      },
      mutations: {
        retry: false,
        networkMode: 'always',
      },
    },
  });

  const renderResult = render(ui, {
    wrapper: (props) => (
      <AllTheProviders
        {...props}
        store={testStore}
        queryClient={testQueryClient}
        initialRoutes={initialRoutes}
      />
    ),
    ...renderOptions,
  });

  return {
    ...renderResult,
    store: testStore,
    queryClient: testQueryClient,
  };
};

// Re-export everything
export * from '@testing-library/react';
export { customRender as render };
