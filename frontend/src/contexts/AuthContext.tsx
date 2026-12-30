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
    // Check for stored token and validate on app start
    const initializeAuth = async () => {
      const token = localStorage.getItem('token');
      if (token) {
        try {
          const response = await ApiService.verifyToken();
          if (response.valid && response.user) {
            // /verify-token returns a slim user without assigned_projects; load the
            // full record so project access checks (and the persisted selected
            // project) work after a page reload.
            let currentUser = response.user;
            try {
              currentUser = await ApiService.getCurrentUser();
            } catch {
              // fall back to the slim verify-token user
            }
            setUser(currentUser);
            // Restore the selected project BEFORE loading flips to false,
            // otherwise ProjectRequiredRoute redirects to /projects on the
            // first render after a reload.
            const storedProject = localStorage.getItem('selectedProject');
            if (storedProject) {
              try {
                const project = JSON.parse(storedProject);
                const hasAccess = (Array.isArray(currentUser.assigned_projects) &&
                  currentUser.assigned_projects.some(p => p.id === project.id)) ||
                  currentUser.role === 'admin';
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
          console.error('Token verification failed:', error);
          localStorage.removeItem('token');
        }
      }
      setLoading(false);
    };

    initializeAuth();
  }, []);

  const login = async (email: string, password: string): Promise<void> => {
    try {
      const response = await ApiService.login({ username: email, password });
      const { access_token, user: userData } = response;
      
      localStorage.setItem('token', access_token);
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
    // Revoke the token server-side so a copied token stops working; the local
    // state is cleared even when that call fails (offline, expired session).
    try {
      await ApiService.logout();
    } catch (error) {
      // Already invalid or unreachable: nothing left to revoke.
    }
    localStorage.removeItem('token');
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
