import React, { createContext, useState, useContext, useEffect, ReactNode } from 'react';
import { User, Project, AuthContextType } from '../types';
import ApiService from '../services/api';
import PasswordChangeDialog from '../components/Auth/PasswordChangeDialog';

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};

interface AuthProviderProps {
  children: ReactNode;
}

export const AuthProvider: React.FC<AuthProviderProps> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedProject, setSelectedProject] = useState<Project | null>(null);
  const [showPasswordChangeDialog, setShowPasswordChangeDialog] = useState(false);

  useEffect(() => {
    // The session JWT lives in an HttpOnly cookie; ask the API who we are on
    // every app start instead of reading a token from localStorage. Skip the
    // probe on /login: there is no session yet, and an in-flight 401 finishing
    // after a successful login would otherwise trip the global interceptor.
    const initializeAuth = async () => {
      if (window.location.pathname === '/login') {
        setLoading(false);
        return;
      }
      try {
        const response = await ApiService.verifyToken();
        if (response.valid && response.user) {
          setUser(response.user);
          // Hydrate the persisted project before clearing `loading` so
          // ProjectRequiredRoute does not redirect to /projects during a full
          // page reload/goto (the [user] effect runs after the first render).
          const storedProject = localStorage.getItem('selectedProject');
          if (storedProject) {
            try {
              const project = JSON.parse(storedProject);
              const assigned = response.user.assigned_projects || [];
              const hasAccess = assigned.some((p: Project) => p.id === project.id) || response.user.role === 'admin';
              if (hasAccess) {
                setSelectedProject(project);
              } else {
                localStorage.removeItem('selectedProject');
              }
            } catch (error) {
              console.error('Failed to parse stored project:', error);
              localStorage.removeItem('selectedProject');
            }
          }
        }
      } catch (error) {
        // No valid cookie session on first visit: the interceptor/route guard
        // handles the redirect to /login. Nothing was stored in localStorage.
      }
      setLoading(false);
    };

    initializeAuth();
  }, []);

  useEffect(() => {
    // Load selected project from localStorage
    const storedProject = localStorage.getItem('selectedProject');
    if (storedProject && user) {
      try {
        const project = JSON.parse(storedProject);
        // Verify user has access to this project
        const hasAccess = (user.assigned_projects || []).some(p => p.id === project.id) || user.role === 'admin';
        if (hasAccess) {
          setSelectedProject(project);
        } else {
          localStorage.removeItem('selectedProject');
        }
      } catch (error) {
        console.error('Failed to parse stored project:', error);
        localStorage.removeItem('selectedProject');
      }
    }
  }, [user]);

  const login = async (email: string, password: string): Promise<void> => {
    try {
      const response = await ApiService.login({ username: email, password });
      const { user: userData } = response;

      // The JWT is set as an HttpOnly cookie by the API; never persist it in JS.
      setUser(userData);

      // Clear any existing project selection
      setSelectedProject(null);
      localStorage.removeItem('selectedProject');

      // Check if password change is required
      if (userData.password_change_required) {
        setShowPasswordChangeDialog(true);
      }

    } catch (error: any) {
      throw new Error(error.response?.data?.detail || 'Login failed');
    }
  };

  const logout = async () => {
    // Revoke the token server-side so a copied cookie stops working and clear
    // the HttpOnly cookie; local state is cleared even if the call fails.
    try {
      await ApiService.logout();
    } catch (error) {
      // Already invalid or unreachable: nothing left to revoke.
    }
    localStorage.removeItem('selectedProject');
    setUser(null);
    setSelectedProject(null);
  };

  const updateSelectedProject = (project: Project | null) => {
    setSelectedProject(project);
    if (project) {
      localStorage.setItem('selectedProject', JSON.stringify(project));
    } else {
      localStorage.removeItem('selectedProject');
    }
  };

  const canEdit = (): boolean => {
    if (!user) return false;
    return user.role === 'admin' || user.role === 'inspector';
  };

  const canDelete = (): boolean => {
    if (!user) return false;
    return user.role === 'admin';
  };

  const isAdmin = (): boolean => {
    if (!user) return false;
    return user.role === 'admin';
  };

  const handlePasswordChangeSuccess = async () => {
    setShowPasswordChangeDialog(false);
    // Changing the password revokes every token for the account, so the
    // session must be re-established with the new password.
    await logout();
  };

  const value: AuthContextType = {
    user,
    login,
    logout,
    loading,
    selectedProject,
    setSelectedProject: updateSelectedProject,
    canEdit,
    canDelete,
    isAdmin,
  };

  return (
    <AuthContext.Provider value={value}>
      {children}
      <PasswordChangeDialog
        open={showPasswordChangeDialog}
        onClose={() => setShowPasswordChangeDialog(false)}
        onSuccess={handlePasswordChangeSuccess}
      />
    </AuthContext.Provider>
  );
};
