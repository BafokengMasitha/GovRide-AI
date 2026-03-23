import React, { useState, useEffect } from 'react';
import { Calendar, Clock, MapPin, Users, Car, CheckCircle, XCircle, QrCode, Hash, TrendingUp, BarChart3, AlertTriangle } from 'lucide-react';

// ==================== MOCK DATA & STATE ====================
const mockEmployees = [
  { user_id: "U001", name: "Thabo Mohapi", role: "employee", ministry_id: "M001" },
  { user_id: "U002", name: "Molupi Lekhanya", role: "employee", ministry_id: "M002" }
];

const mockAdminManagers = [
  { user_id: "A001", name: "Mampho Nthunya", role: "admin_manager", ministry_id: "M001" },
  { user_id: "A002", name: "Lerato Moeti", role: "admin_manager", ministry_id: "M002" }
];

const mockFleetManagers = [
  { user_id: "F001", name: "Pheko Matela", role: "fleet_manager", ministry_id: "MFM001" }
];

const mockDrivers = [
  { user_id: "D001", name: "Teboho Mohlomi", role: "driver", ministry_id: "MFM001" },
  { user_id: "D002", name: "Lineo Seeiso", role: "driver", ministry_id: "MFM001" }
];

const mockVehicles = [
  { vehicle_id: "V001", registration: "ABC-123", type: "sedan", fuel: "petrol", status: "available" },
  { vehicle_id: "V002", registration: "XYZ-456", type: "4x4", fuel: "diesel", status: "available" },
  { vehicle_id: "V003", registration: "DEF-789", type: "van", fuel: "diesel", status: "available" }
];

// ==================== MAIN APP ====================
const GovRideApp = () => {
  const [currentUser, setCurrentUser] = useState(null);
  const [userRole, setUserRole] = useState(null);
  const [trips, setTrips] = useState([]);
  
  const addTrip = (newTrip) => {
    setTrips(prev => [...prev, { 
      ...newTrip, 
      request_id: `TR${(trips.length + 1).toString().padStart(3, '0')}`,
      status: 'pending',
      created_at: new Date().toISOString()
    }]);
  };

  const updateTrip = (tripId, updates) => {
    setTrips(prev => prev.map(t => t.request_id === tripId ? { ...t, ...updates } : t));
  };

  if (!userRole) {
    return <LoginScreen onLogin={(role, user) => { setUserRole(role); setCurrentUser(user); }} />;
  }

  return (
    <div style={{ 
      minHeight: '100vh', 
      background: 'linear-gradient(135deg, #0a0a0a 0%, #1a1a1a 50%, #0f0f0f 100%)',
      fontFamily: '"DM Sans", -apple-system, sans-serif',
      color: '#e8e8e8'
    }}>
      <Header userRole={userRole} currentUser={currentUser} onLogout={() => { setUserRole(null); setCurrentUser(null); }} />
      
      <div style={{ maxWidth: '1400px', margin: '0 auto', padding: '2rem' }}>
        {userRole === 'employee' && (
          <EmployeeView 
            trips={trips.filter(t => t.user_id === currentUser?.user_id)} 
            onCreateTrip={addTrip}
            currentUser={currentUser}
          />
        )}
        
        {userRole === 'admin_manager' && (
          <AdminManagerView 
            trips={trips.filter(t => {
              const employee = mockEmployees.find(e => e.user_id === t.user_id);
              return employee?.ministry_id === currentUser?.ministry_id;
            })}
            onUpdateTrip={updateTrip}
            currentUser={currentUser}
          />
        )}
        
        {userRole === 'fleet_manager' && (
          <FleetManagerView 
            trips={trips.filter(t => t.status === 'approved' || t.status === 'allocated')}
            vehicles={mockVehicles}
            drivers={mockDrivers}
            onUpdateTrip={updateTrip}
            currentUser={currentUser}
          />
        )}
        
        {userRole === 'driver' && (
          <DriverView 
            trips={trips.filter(t => t.assigned_driver === currentUser?.name && (t.status === 'allocated' || t.status === 'ongoing'))}
            onUpdateTrip={updateTrip}
            currentUser={currentUser}
          />
        )}
      </div>
    </div>
  );
};

// ==================== COMPONENTS ====================

const Header = ({ userRole, currentUser, onLogout }) => (
  <header style={{
    background: 'rgba(18, 18, 18, 0.95)',
    backdropFilter: 'blur(20px)',
    borderBottom: '1px solid rgba(255, 255, 255, 0.06)',
    padding: '1.5rem 2rem',
    position: 'sticky',
    top: 0,
    zIndex: 1000,
    boxShadow: '0 8px 32px rgba(0, 0, 0, 0.4)'
  }}>
    <div style={{ maxWidth: '1400px', margin: '0 auto', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
        <div style={{
          width: '48px',
          height: '48px',
          background: 'linear-gradient(135deg, #fff 0%, #d0d0d0 100%)',
          borderRadius: '12px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          fontWeight: 900,
          fontSize: '1.5rem',
          color: '#000',
          letterSpacing: '-0.02em'
        }}>G</div>
        <div>
          <h1 style={{ 
            margin: 0, 
            fontSize: '1.75rem', 
            fontWeight: 700,
            background: 'linear-gradient(135deg, #ffffff 0%, #a0a0a0 100%)',
            WebkitBackgroundClip: 'text',
            WebkitTextFillColor: 'transparent',
            letterSpacing: '-0.03em'
          }}>GovRide</h1>
          <p style={{ margin: 0, fontSize: '0.875rem', color: '#888', fontWeight: 500 }}>
            Fleet Management System
          </p>
        </div>
      </div>
      
      <div style={{ display: 'flex', alignItems: 'center', gap: '2rem' }}>
        <div style={{ textAlign: 'right' }}>
          <div style={{ fontSize: '0.9rem', fontWeight: 600, color: '#e0e0e0' }}>{currentUser?.name}</div>
          <div style={{ 
            fontSize: '0.75rem', 
            color: '#888',
            textTransform: 'uppercase',
            letterSpacing: '0.05em',
            fontWeight: 600
          }}>
            {userRole.replace('_', ' ')}
          </div>
        </div>
        <button onClick={onLogout} style={{
          padding: '0.75rem 1.5rem',
          background: 'rgba(255, 255, 255, 0.05)',
          border: '1px solid rgba(255, 255, 255, 0.1)',
          borderRadius: '8px',
          color: '#e0e0e0',
          cursor: 'pointer',
          fontWeight: 600,
          fontSize: '0.875rem',
          transition: 'all 0.2s',
          fontFamily: 'inherit'
        }} onMouseOver={e => {
          e.target.style.background = 'rgba(255, 255, 255, 0.1)';
          e.target.style.borderColor = 'rgba(255, 255, 255, 0.2)';
        }} onMouseOut={e => {
          e.target.style.background = 'rgba(255, 255, 255, 0.05)';
          e.target.style.borderColor = 'rgba(255, 255, 255, 0.1)';
        }}>
          Logout
        </button>
      </div>
    </div>
  </header>
);

const LoginScreen = ({ onLogin }) => {
  const [selectedRole, setSelectedRole] = useState('');
  const [selectedUser, setSelectedUser] = useState('');

  const roles = {
    employee: mockEmployees,
    admin_manager: mockAdminManagers,
    fleet_manager: mockFleetManagers,
    driver: mockDrivers
  };

  return (
    <div style={{
      minHeight: '100vh',
      background: 'linear-gradient(135deg, #0a0a0a 0%, #1a1a1a 50%, #0f0f0f 100%)',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      fontFamily: '"DM Sans", -apple-system, sans-serif',
      padding: '2rem'
    }}>
      <div style={{
        background: 'rgba(24, 24, 24, 0.8)',
        backdropFilter: 'blur(20px)',
        border: '1px solid rgba(255, 255, 255, 0.08)',
        borderRadius: '24px',
        padding: '3rem',
        maxWidth: '480px',
        width: '100%',
        boxShadow: '0 24px 48px rgba(0, 0, 0, 0.6)'
      }}>
        <div style={{
          width: '64px',
          height: '64px',
          background: 'linear-gradient(135deg, #fff 0%, #d0d0d0 100%)',
          borderRadius: '16px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          fontWeight: 900,
          fontSize: '2rem',
          color: '#000',
          margin: '0 auto 2rem',
          letterSpacing: '-0.02em'
        }}>G</div>
        
        <h1 style={{
          fontSize: '2.5rem',
          fontWeight: 800,
          textAlign: 'center',
          marginBottom: '0.5rem',
          background: 'linear-gradient(135deg, #ffffff 0%, #a0a0a0 100%)',
          WebkitBackgroundClip: 'text',
          WebkitTextFillColor: 'transparent',
          letterSpacing: '-0.03em'
        }}>Welcome to GovRide</h1>
        
        <p style={{
          textAlign: 'center',
          color: '#888',
          marginBottom: '2.5rem',
          fontSize: '1rem',
          fontWeight: 500
        }}>Select your role to continue</p>

        <div style={{ marginBottom: '1.5rem' }}>
          <label style={{ 
            display: 'block', 
            marginBottom: '0.5rem', 
            color: '#b0b0b0',
            fontSize: '0.875rem',
            fontWeight: 600,
            textTransform: 'uppercase',
            letterSpacing: '0.05em'
          }}>Role</label>
          <select 
            value={selectedRole}
            onChange={(e) => { setSelectedRole(e.target.value); setSelectedUser(''); }}
            style={{
              width: '100%',
              padding: '1rem',
              background: 'rgba(255, 255, 255, 0.05)',
              border: '1px solid rgba(255, 255, 255, 0.1)',
              borderRadius: '12px',
              color: '#e0e0e0',
              fontSize: '1rem',
              fontFamily: 'inherit',
              fontWeight: 500,
              cursor: 'pointer'
            }}
          >
            <option value="">Choose a role...</option>
            <option value="employee">Employee</option>
            <option value="admin_manager">Admin Manager</option>
            <option value="fleet_manager">Fleet Manager</option>
            <option value="driver">Driver</option>
          </select>
        </div>

        {selectedRole && (
          <div style={{ marginBottom: '2rem' }}>
            <label style={{ 
              display: 'block', 
              marginBottom: '0.5rem', 
              color: '#b0b0b0',
              fontSize: '0.875rem',
              fontWeight: 600,
              textTransform: 'uppercase',
              letterSpacing: '0.05em'
            }}>User</label>
            <select 
              value={selectedUser}
              onChange={(e) => setSelectedUser(e.target.value)}
              style={{
                width: '100%',
                padding: '1rem',
                background: 'rgba(255, 255, 255, 0.05)',
                border: '1px solid rgba(255, 255, 255, 0.1)',
                borderRadius: '12px',
                color: '#e0e0e0',
                fontSize: '1rem',
                fontFamily: 'inherit',
                fontWeight: 500,
                cursor: 'pointer'
              }}
            >
              <option value="">Select user...</option>
              {roles[selectedRole].map(user => (
                <option key={user.user_id} value={user.user_id}>{user.name}</option>
              ))}
            </select>
          </div>
        )}

        <button
          disabled={!selectedUser}
          onClick={() => {
            const user = roles[selectedRole].find(u => u.user_id === selectedUser);
            onLogin(selectedRole, user);
          }}
          style={{
            width: '100%',
            padding: '1rem',
            background: selectedUser ? 'linear-gradient(135deg, #fff 0%, #d0d0d0 100%)' : 'rgba(255, 255, 255, 0.1)',
            border: 'none',
            borderRadius: '12px',
            color: '#000',
            fontSize: '1rem',
            fontWeight: 700,
            cursor: selectedUser ? 'pointer' : 'not-allowed',
            opacity: selectedUser ? 1 : 0.5,
            transition: 'all 0.3s',
            letterSpacing: '0.02em'
          }}
          onMouseOver={e => {
            if (selectedUser) {
              e.target.style.transform = 'translateY(-2px)';
              e.target.style.boxShadow = '0 8px 24px rgba(255, 255, 255, 0.2)';
            }
          }}
          onMouseOut={e => {
            e.target.style.transform = 'translateY(0)';
            e.target.style.boxShadow = 'none';
          }}
        >
          Login to Dashboard
        </button>
      </div>
    </div>
  );
};

// ==================== EMPLOYEE VIEW ====================
const EmployeeView = ({ trips, onCreateTrip, currentUser }) => {
  const [showForm, setShowForm] = useState(false);
  const [formData, setFormData] = useState({
    pickup_location: '',
    destination: '',
    trip_date: '',
    trip_time: '',
    purpose: '',
    passengers: 1
  });

  const handleSubmit = (e) => {
    e.preventDefault();
    onCreateTrip({
      ...formData,
      user_id: currentUser.user_id,
      trip_date: `${formData.trip_date}T${formData.trip_time}`
    });
    setFormData({
      pickup_location: '',
      destination: '',
      trip_date: '',
      trip_time: '',
      purpose: '',
      passengers: 1
    });
    setShowForm(false);
  };

  return (
    <div>
      <div style={{ marginBottom: '2rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h2 style={{ 
          fontSize: '2rem', 
          fontWeight: 700, 
          margin: 0,
          background: 'linear-gradient(135deg, #ffffff 0%, #a0a0a0 100%)',
          WebkitBackgroundClip: 'text',
          WebkitTextFillColor: 'transparent',
          letterSpacing: '-0.02em'
        }}>My Trip Requests</h2>
        <button onClick={() => setShowForm(!showForm)} style={{
          padding: '0.875rem 1.75rem',
          background: 'linear-gradient(135deg, #fff 0%, #d0d0d0 100%)',
          border: 'none',
          borderRadius: '12px',
          color: '#000',
          fontSize: '0.95rem',
          fontWeight: 700,
          cursor: 'pointer',
          transition: 'all 0.3s',
          fontFamily: 'inherit',
          letterSpacing: '0.01em'
        }} onMouseOver={e => {
          e.target.style.transform = 'translateY(-2px)';
          e.target.style.boxShadow = '0 8px 24px rgba(255, 255, 255, 0.2)';
        }} onMouseOut={e => {
          e.target.style.transform = 'translateY(0)';
          e.target.style.boxShadow = 'none';
        }}>
          {showForm ? 'Cancel' : '+ New Trip Request'}
        </button>
      </div>

      {showForm && (
        <div style={{
          background: 'rgba(24, 24, 24, 0.6)',
          backdropFilter: 'blur(20px)',
          border: '1px solid rgba(255, 255, 255, 0.08)',
          borderRadius: '16px',
          padding: '2rem',
          marginBottom: '2rem',
          boxShadow: '0 12px 32px rgba(0, 0, 0, 0.4)'
        }}>
          <h3 style={{ marginTop: 0, marginBottom: '1.5rem', fontSize: '1.25rem', fontWeight: 700, color: '#e8e8e8' }}>
            Create New Trip Request
          </h3>
          <form onSubmit={handleSubmit}>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1.25rem', marginBottom: '1.25rem' }}>
              <FormInput 
                label="Pickup Location" 
                icon={<MapPin size={18} />}
                value={formData.pickup_location}
                onChange={(e) => setFormData({...formData, pickup_location: e.target.value})}
                placeholder="e.g., Ministry Building"
                required
              />
              <FormInput 
                label="Destination" 
                icon={<MapPin size={18} />}
                value={formData.destination}
                onChange={(e) => setFormData({...formData, destination: e.target.value})}
                placeholder="e.g., Conference Center"
                required
              />
            </div>
            
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '1.25rem', marginBottom: '1.25rem' }}>
              <FormInput 
                label="Date" 
                icon={<Calendar size={18} />}
                type="date"
                value={formData.trip_date}
                onChange={(e) => setFormData({...formData, trip_date: e.target.value})}
                required
              />
              <FormInput 
                label="Time" 
                icon={<Clock size={18} />}
                type="time"
                value={formData.trip_time}
                onChange={(e) => setFormData({...formData, trip_time: e.target.value})}
                required
              />
              <FormInput 
                label="Passengers" 
                icon={<Users size={18} />}
                type="number"
                min="1"
                value={formData.passengers}
                onChange={(e) => setFormData({...formData, passengers: parseInt(e.target.value)})}
                required
              />
            </div>

            <FormInput 
              label="Purpose of Trip" 
              value={formData.purpose}
              onChange={(e) => setFormData({...formData, purpose: e.target.value})}
              placeholder="Describe the purpose of your trip..."
              textarea
              required
            />

            <button type="submit" style={{
              width: '100%',
              padding: '1rem',
              background: 'linear-gradient(135deg, #fff 0%, #d0d0d0 100%)',
              border: 'none',
              borderRadius: '12px',
              color: '#000',
              fontSize: '1rem',
              fontWeight: 700,
              cursor: 'pointer',
              marginTop: '1rem',
              transition: 'all 0.3s',
              fontFamily: 'inherit'
            }} onMouseOver={e => {
              e.target.style.transform = 'translateY(-2px)';
              e.target.style.boxShadow = '0 8px 24px rgba(255, 255, 255, 0.2)';
            }} onMouseOut={e => {
              e.target.style.transform = 'translateY(0)';
              e.target.style.boxShadow = 'none';
            }}>
              Submit Request
            </button>
          </form>
        </div>
      )}

      <div style={{ display: 'grid', gap: '1.25rem' }}>
        {trips.length === 0 ? (
          <EmptyState message="No trip requests yet. Create your first trip request!" />
        ) : (
          trips.map(trip => <TripCard key={trip.request_id} trip={trip} viewType="employee" />)
        )}
      </div>
    </div>
  );
};

// ==================== ADMIN MANAGER VIEW ====================
const AdminManagerView = ({ trips, onUpdateTrip, currentUser }) => {
  const pendingTrips = trips.filter(t => t.status === 'pending');
  const approvedTrips = trips.filter(t => t.status === 'approved' || t.status === 'allocated' || t.status === 'ongoing');
  const rejectedTrips = trips.filter(t => t.status === 'rejected');

  const handleApprove = (tripId) => {
    onUpdateTrip(tripId, { 
      status: 'approved', 
      approved_by_admin: currentUser.name,
      approved_at: new Date().toISOString()
    });
  };

  const handleReject = (tripId) => {
    onUpdateTrip(tripId, { 
      status: 'rejected',
      approved_by_admin: currentUser.name,
      rejected_at: new Date().toISOString()
    });
  };

  return (
    <div>
      <h2 style={{ 
        fontSize: '2rem', 
        fontWeight: 700, 
        marginBottom: '2rem',
        background: 'linear-gradient(135deg, #ffffff 0%, #a0a0a0 100%)',
        WebkitBackgroundClip: 'text',
        WebkitTextFillColor: 'transparent',
        letterSpacing: '-0.02em'
      }}>Trip Approval Dashboard</h2>

      {/* Stats Cards */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '1.25rem', marginBottom: '2.5rem' }}>
        <StatCard title="Pending" value={pendingTrips.length} icon={<Clock />} color="#f59e0b" />
        <StatCard title="Approved" value={approvedTrips.length} icon={<CheckCircle />} color="#10b981" />
        <StatCard title="Rejected" value={rejectedTrips.length} icon={<XCircle />} color="#ef4444" />
      </div>

      <h3 style={{ fontSize: '1.5rem', fontWeight: 700, marginBottom: '1.5rem', color: '#e8e8e8' }}>
        Pending Approvals
      </h3>
      <div style={{ display: 'grid', gap: '1.25rem', marginBottom: '3rem' }}>
        {pendingTrips.length === 0 ? (
          <EmptyState message="No pending trip requests" />
        ) : (
          pendingTrips.map(trip => (
            <TripCard 
              key={trip.request_id} 
              trip={trip} 
              viewType="admin"
              onApprove={() => handleApprove(trip.request_id)}
              onReject={() => handleReject(trip.request_id)}
            />
          ))
        )}
      </div>

      <h3 style={{ fontSize: '1.5rem', fontWeight: 700, marginBottom: '1.5rem', color: '#e8e8e8' }}>
        Approved Trips
      </h3>
      <div style={{ display: 'grid', gap: '1.25rem' }}>
        {approvedTrips.length === 0 ? (
          <EmptyState message="No approved trips" />
        ) : (
          approvedTrips.map(trip => <TripCard key={trip.request_id} trip={trip} viewType="admin" />)
        )}
      </div>
    </div>
  );
};

// ==================== FLEET MANAGER VIEW ====================
const FleetManagerView = ({ trips, vehicles, drivers, onUpdateTrip, currentUser }) => {
  const [selectedTrip, setSelectedTrip] = useState(null);
  const [selectedVehicle, setSelectedVehicle] = useState('');
  const [selectedDriver, setSelectedDriver] = useState('');

  const handleAllocate = () => {
    if (!selectedTrip || !selectedVehicle || !selectedDriver) return;
    
    const vehicle = vehicles.find(v => v.vehicle_id === selectedVehicle);
    const driver = drivers.find(d => d.user_id === selectedDriver);
    
    // Generate mock token
    const token = Math.random().toString(36).substring(2, 8).toUpperCase();
    
    onUpdateTrip(selectedTrip.request_id, {
      status: 'allocated',
      assigned_vehicle: vehicle.registration,
      assigned_driver: driver.name,
      recommended_by_fleet_manager: currentUser.name,
      trip_token: token,
      allocated_at: new Date().toISOString()
    });
    
    setSelectedTrip(null);
    setSelectedVehicle('');
    setSelectedDriver('');
  };

  const approvedTrips = trips.filter(t => t.status === 'approved');
  const allocatedTrips = trips.filter(t => t.status === 'allocated');

  return (
    <div>
      <h2 style={{ 
        fontSize: '2rem', 
        fontWeight: 700, 
        marginBottom: '2rem',
        background: 'linear-gradient(135deg, #ffffff 0%, #a0a0a0 100%)',
        WebkitBackgroundClip: 'text',
        WebkitTextFillColor: 'transparent',
        letterSpacing: '-0.02em'
      }}>Fleet Allocation Dashboard</h2>

      {/* Fleet Overview */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '1.25rem', marginBottom: '2.5rem' }}>
        <StatCard title="Available Vehicles" value={vehicles.filter(v => v.status === 'available').length} icon={<Car />} color="#3b82f6" />
        <StatCard title="Active Drivers" value={drivers.length} icon={<Users />} color="#8b5cf6" />
        <StatCard title="Pending Allocation" value={approvedTrips.length} icon={<AlertTriangle />} color="#f59e0b" />
      </div>

      <h3 style={{ fontSize: '1.5rem', fontWeight: 700, marginBottom: '1.5rem', color: '#e8e8e8' }}>
        Trips Awaiting Allocation
      </h3>
      <div style={{ display: 'grid', gap: '1.25rem', marginBottom: '3rem' }}>
        {approvedTrips.length === 0 ? (
          <EmptyState message="No trips awaiting allocation" />
        ) : (
          approvedTrips.map(trip => (
            <TripCard 
              key={trip.request_id} 
              trip={trip} 
              viewType="fleet"
              onAllocate={() => setSelectedTrip(trip)}
            />
          ))
        )}
      </div>

      {selectedTrip && (
        <div style={{
          position: 'fixed',
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          background: 'rgba(0, 0, 0, 0.8)',
          backdropFilter: 'blur(8px)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          zIndex: 2000,
          padding: '2rem'
        }} onClick={() => setSelectedTrip(null)}>
          <div style={{
            background: 'rgba(24, 24, 24, 0.95)',
            border: '1px solid rgba(255, 255, 255, 0.1)',
            borderRadius: '16px',
            padding: '2rem',
            maxWidth: '600px',
            width: '100%',
            boxShadow: '0 24px 48px rgba(0, 0, 0, 0.6)'
          }} onClick={e => e.stopPropagation()}>
            <h3 style={{ marginTop: 0, marginBottom: '1.5rem', fontSize: '1.5rem', fontWeight: 700, color: '#e8e8e8' }}>
              Allocate Resources - {selectedTrip.request_id}
            </h3>
            
            <div style={{ marginBottom: '1.5rem' }}>
              <label style={{ 
                display: 'block', 
                marginBottom: '0.5rem', 
                color: '#b0b0b0',
                fontSize: '0.875rem',
                fontWeight: 600,
                textTransform: 'uppercase',
                letterSpacing: '0.05em'
              }}>Select Vehicle</label>
              <select 
                value={selectedVehicle}
                onChange={(e) => setSelectedVehicle(e.target.value)}
                style={{
                  width: '100%',
                  padding: '1rem',
                  background: 'rgba(255, 255, 255, 0.05)',
                  border: '1px solid rgba(255, 255, 255, 0.1)',
                  borderRadius: '12px',
                  color: '#e0e0e0',
                  fontSize: '1rem',
                  fontFamily: 'inherit',
                  fontWeight: 500
                }}
              >
                <option value="">Choose a vehicle...</option>
                {vehicles.filter(v => v.status === 'available').map(vehicle => (
                  <option key={vehicle.vehicle_id} value={vehicle.vehicle_id}>
                    {vehicle.registration} - {vehicle.type} ({vehicle.fuel})
                  </option>
                ))}
              </select>
            </div>

            <div style={{ marginBottom: '2rem' }}>
              <label style={{ 
                display: 'block', 
                marginBottom: '0.5rem', 
                color: '#b0b0b0',
                fontSize: '0.875rem',
                fontWeight: 600,
                textTransform: 'uppercase',
                letterSpacing: '0.05em'
              }}>Select Driver</label>
              <select 
                value={selectedDriver}
                onChange={(e) => setSelectedDriver(e.target.value)}
                style={{
                  width: '100%',
                  padding: '1rem',
                  background: 'rgba(255, 255, 255, 0.05)',
                  border: '1px solid rgba(255, 255, 255, 0.1)',
                  borderRadius: '12px',
                  color: '#e0e0e0',
                  fontSize: '1rem',
                  fontFamily: 'inherit',
                  fontWeight: 500
                }}
              >
                <option value="">Choose a driver...</option>
                {drivers.map(driver => (
                  <option key={driver.user_id} value={driver.user_id}>
                    {driver.name}
                  </option>
                ))}
              </select>
            </div>

            <div style={{ display: 'flex', gap: '1rem' }}>
              <button onClick={() => setSelectedTrip(null)} style={{
                flex: 1,
                padding: '1rem',
                background: 'rgba(255, 255, 255, 0.05)',
                border: '1px solid rgba(255, 255, 255, 0.1)',
                borderRadius: '12px',
                color: '#e0e0e0',
                fontSize: '1rem',
                fontWeight: 600,
                cursor: 'pointer',
                fontFamily: 'inherit'
              }}>
                Cancel
              </button>
              <button 
                onClick={handleAllocate}
                disabled={!selectedVehicle || !selectedDriver}
                style={{
                  flex: 1,
                  padding: '1rem',
                  background: (selectedVehicle && selectedDriver) ? 'linear-gradient(135deg, #fff 0%, #d0d0d0 100%)' : 'rgba(255, 255, 255, 0.1)',
                  border: 'none',
                  borderRadius: '12px',
                  color: '#000',
                  fontSize: '1rem',
                  fontWeight: 700,
                  cursor: (selectedVehicle && selectedDriver) ? 'pointer' : 'not-allowed',
                  opacity: (selectedVehicle && selectedDriver) ? 1 : 0.5,
                  fontFamily: 'inherit'
                }}
              >
                Allocate
              </button>
            </div>
          </div>
        </div>
      )}

      <h3 style={{ fontSize: '1.5rem', fontWeight: 700, marginBottom: '1.5rem', color: '#e8e8e8' }}>
        Allocated Trips
      </h3>
      <div style={{ display: 'grid', gap: '1.25rem' }}>
        {allocatedTrips.length === 0 ? (
          <EmptyState message="No allocated trips" />
        ) : (
          allocatedTrips.map(trip => <TripCard key={trip.request_id} trip={trip} viewType="fleet" />)
        )}
      </div>
    </div>
  );
};

// ==================== DRIVER VIEW ====================
const DriverView = ({ trips, onUpdateTrip, currentUser }) => {
  const [enteredToken, setEnteredToken] = useState('');
  const [selectedTrip, setSelectedTrip] = useState(null);

  const handleStartTrip = () => {
    if (selectedTrip && selectedTrip.trip_token === enteredToken) {
      onUpdateTrip(selectedTrip.request_id, {
        status: 'ongoing',
        start_time: new Date().toISOString()
      });
      setSelectedTrip(null);
      setEnteredToken('');
    }
  };

  const handleEndTrip = (tripId) => {
    onUpdateTrip(tripId, {
      status: 'completed',
      end_time: new Date().toISOString()
    });
  };

  const allocatedTrips = trips.filter(t => t.status === 'allocated');
  const ongoingTrips = trips.filter(t => t.status === 'ongoing');

  return (
    <div>
      <h2 style={{ 
        fontSize: '2rem', 
        fontWeight: 700, 
        marginBottom: '2rem',
        background: 'linear-gradient(135deg, #ffffff 0%, #a0a0a0 100%)',
        WebkitBackgroundClip: 'text',
        WebkitTextFillColor: 'transparent',
        letterSpacing: '-0.02em'
      }}>My Assigned Trips</h2>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '1.25rem', marginBottom: '2.5rem' }}>
        <StatCard title="Upcoming Trips" value={allocatedTrips.length} icon={<Calendar />} color="#3b82f6" />
        <StatCard title="Ongoing Trips" value={ongoingTrips.length} icon={<Car />} color="#10b981" />
      </div>

      <h3 style={{ fontSize: '1.5rem', fontWeight: 700, marginBottom: '1.5rem', color: '#e8e8e8' }}>
        Upcoming Trips
      </h3>
      <div style={{ display: 'grid', gap: '1.25rem', marginBottom: '3rem' }}>
        {allocatedTrips.length === 0 ? (
          <EmptyState message="No upcoming trips" />
        ) : (
          allocatedTrips.map(trip => (
            <TripCard 
              key={trip.request_id} 
              trip={trip} 
              viewType="driver"
              onStartTrip={() => setSelectedTrip(trip)}
            />
          ))
        )}
      </div>

      {selectedTrip && (
        <div style={{
          position: 'fixed',
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          background: 'rgba(0, 0, 0, 0.8)',
          backdropFilter: 'blur(8px)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          zIndex: 2000,
          padding: '2rem'
        }} onClick={() => setSelectedTrip(null)}>
          <div style={{
            background: 'rgba(24, 24, 24, 0.95)',
            border: '1px solid rgba(255, 255, 255, 0.1)',
            borderRadius: '16px',
            padding: '2rem',
            maxWidth: '500px',
            width: '100%',
            boxShadow: '0 24px 48px rgba(0, 0, 0, 0.6)',
            textAlign: 'center'
          }} onClick={e => e.stopPropagation()}>
            <Hash size={48} style={{ color: '#888', margin: '0 auto 1.5rem' }} />
            <h3 style={{ marginTop: 0, marginBottom: '1rem', fontSize: '1.5rem', fontWeight: 700, color: '#e8e8e8' }}>
              Enter Authentication Token
            </h3>
            <p style={{ color: '#888', marginBottom: '2rem' }}>
              Request the 6-character token from the employee to start the trip
            </p>
            
            <input
              type="text"
              value={enteredToken}
              onChange={(e) => setEnteredToken(e.target.value.toUpperCase())}
              placeholder="Enter token..."
              maxLength="6"
              style={{
                width: '100%',
                padding: '1.25rem',
                background: 'rgba(255, 255, 255, 0.05)',
                border: '1px solid rgba(255, 255, 255, 0.1)',
                borderRadius: '12px',
                color: '#e0e0e0',
                fontSize: '1.5rem',
                fontFamily: '"JetBrains Mono", monospace',
                textAlign: 'center',
                letterSpacing: '0.5em',
                fontWeight: 700,
                marginBottom: '1.5rem'
              }}
            />

            <div style={{ display: 'flex', gap: '1rem' }}>
              <button onClick={() => { setSelectedTrip(null); setEnteredToken(''); }} style={{
                flex: 1,
                padding: '1rem',
                background: 'rgba(255, 255, 255, 0.05)',
                border: '1px solid rgba(255, 255, 255, 0.1)',
                borderRadius: '12px',
                color: '#e0e0e0',
                fontSize: '1rem',
                fontWeight: 600,
                cursor: 'pointer',
                fontFamily: 'inherit'
              }}>
                Cancel
              </button>
              <button 
                onClick={handleStartTrip}
                disabled={enteredToken.length !== 6}
                style={{
                  flex: 1,
                  padding: '1rem',
                  background: enteredToken.length === 6 ? 'linear-gradient(135deg, #10b981 0%, #059669 100%)' : 'rgba(255, 255, 255, 0.1)',
                  border: 'none',
                  borderRadius: '12px',
                  color: '#fff',
                  fontSize: '1rem',
                  fontWeight: 700,
                  cursor: enteredToken.length === 6 ? 'pointer' : 'not-allowed',
                  opacity: enteredToken.length === 6 ? 1 : 0.5,
                  fontFamily: 'inherit'
                }}
              >
                Start Trip
              </button>
            </div>
          </div>
        </div>
      )}

      <h3 style={{ fontSize: '1.5rem', fontWeight: 700, marginBottom: '1.5rem', color: '#e8e8e8' }}>
        Ongoing Trips
      </h3>
      <div style={{ display: 'grid', gap: '1.25rem' }}>
        {ongoingTrips.length === 0 ? (
          <EmptyState message="No ongoing trips" />
        ) : (
          ongoingTrips.map(trip => (
            <TripCard 
              key={trip.request_id} 
              trip={trip} 
              viewType="driver"
              onEndTrip={() => handleEndTrip(trip.request_id)}
            />
          ))
        )}
      </div>
    </div>
  );
};

// ==================== SHARED COMPONENTS ====================

const TripCard = ({ trip, viewType, onApprove, onReject, onAllocate, onStartTrip, onEndTrip }) => {
  const statusColors = {
    pending: '#f59e0b',
    approved: '#3b82f6',
    allocated: '#8b5cf6',
    ongoing: '#10b981',
    completed: '#6b7280',
    rejected: '#ef4444'
  };

  const employee = mockEmployees.find(e => e.user_id === trip.user_id);

  return (
    <div style={{
      background: 'rgba(24, 24, 24, 0.6)',
      backdropFilter: 'blur(20px)',
      border: '1px solid rgba(255, 255, 255, 0.08)',
      borderRadius: '16px',
      padding: '1.75rem',
      transition: 'all 0.3s',
      boxShadow: '0 4px 16px rgba(0, 0, 0, 0.3)'
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '1.25rem' }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '0.5rem' }}>
            <h4 style={{ 
              margin: 0, 
              fontSize: '1.25rem', 
              fontWeight: 700, 
              color: '#e8e8e8',
              letterSpacing: '-0.01em'
            }}>
              {trip.request_id}
            </h4>
            <span style={{
              padding: '0.375rem 0.875rem',
              background: `${statusColors[trip.status]}20`,
              border: `1px solid ${statusColors[trip.status]}40`,
              borderRadius: '20px',
              fontSize: '0.75rem',
              fontWeight: 700,
              color: statusColors[trip.status],
              textTransform: 'uppercase',
              letterSpacing: '0.05em'
            }}>
              {trip.status}
            </span>
          </div>
          {employee && (
            <p style={{ margin: 0, color: '#888', fontSize: '0.9rem', fontWeight: 500 }}>
              Requested by {employee.name}
            </p>
          )}
        </div>
        
        {trip.trip_token && viewType === 'employee' && (
          <div style={{
            background: 'rgba(255, 255, 255, 0.05)',
            border: '1px solid rgba(255, 255, 255, 0.1)',
            borderRadius: '12px',
            padding: '1rem',
            textAlign: 'center'
          }}>
            <div style={{ fontSize: '0.75rem', color: '#888', marginBottom: '0.5rem', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
              Trip Token
            </div>
            <div style={{ 
              fontSize: '1.5rem', 
              fontWeight: 700, 
              color: '#e8e8e8',
              fontFamily: '"JetBrains Mono", monospace',
              letterSpacing: '0.3em'
            }}>
              {trip.trip_token}
            </div>
          </div>
        )}
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '1rem', marginBottom: '1.25rem' }}>
        <InfoItem icon={<MapPin size={16} />} label="From" value={trip.pickup_location} />
        <InfoItem icon={<MapPin size={16} />} label="To" value={trip.destination} />
        <InfoItem icon={<Calendar size={16} />} label="Date" value={new Date(trip.trip_date).toLocaleDateString()} />
        <InfoItem icon={<Users size={16} />} label="Passengers" value={trip.passengers} />
      </div>

      {trip.purpose && (
        <div style={{ 
          padding: '1rem', 
          background: 'rgba(255, 255, 255, 0.03)',
          borderRadius: '8px',
          marginBottom: '1.25rem'
        }}>
          <div style={{ fontSize: '0.75rem', color: '#888', marginBottom: '0.375rem', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
            Purpose
          </div>
          <div style={{ color: '#c0c0c0', fontSize: '0.9rem', lineHeight: '1.5' }}>
            {trip.purpose}
          </div>
        </div>
      )}

      {(trip.assigned_vehicle || trip.assigned_driver) && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '1rem', marginBottom: '1.25rem' }}>
          {trip.assigned_vehicle && <InfoItem icon={<Car size={16} />} label="Vehicle" value={trip.assigned_vehicle} />}
          {trip.assigned_driver && <InfoItem icon={<Users size={16} />} label="Driver" value={trip.assigned_driver} />}
        </div>
      )}

      {viewType === 'admin' && trip.status === 'pending' && (
        <div style={{ display: 'flex', gap: '0.75rem', marginTop: '1.25rem' }}>
          <button onClick={onApprove} style={{
            flex: 1,
            padding: '0.875rem',
            background: 'linear-gradient(135deg, #10b981 0%, #059669 100%)',
            border: 'none',
            borderRadius: '10px',
            color: '#fff',
            fontSize: '0.9rem',
            fontWeight: 700,
            cursor: 'pointer',
            transition: 'all 0.3s',
            fontFamily: 'inherit'
          }} onMouseOver={e => e.target.style.transform = 'translateY(-2px)'}
             onMouseOut={e => e.target.style.transform = 'translateY(0)'}>
            Approve
          </button>
          <button onClick={onReject} style={{
            flex: 1,
            padding: '0.875rem',
            background: 'linear-gradient(135deg, #ef4444 0%, #dc2626 100%)',
            border: 'none',
            borderRadius: '10px',
            color: '#fff',
            fontSize: '0.9rem',
            fontWeight: 700,
            cursor: 'pointer',
            transition: 'all 0.3s',
            fontFamily: 'inherit'
          }} onMouseOver={e => e.target.style.transform = 'translateY(-2px)'}
             onMouseOut={e => e.target.style.transform = 'translateY(0)'}>
            Reject
          </button>
        </div>
      )}

      {viewType === 'fleet' && trip.status === 'approved' && (
        <button onClick={onAllocate} style={{
          width: '100%',
          padding: '0.875rem',
          background: 'linear-gradient(135deg, #fff 0%, #d0d0d0 100%)',
          border: 'none',
          borderRadius: '10px',
          color: '#000',
          fontSize: '0.9rem',
          fontWeight: 700,
          cursor: 'pointer',
          marginTop: '1.25rem',
          transition: 'all 0.3s',
          fontFamily: 'inherit'
        }} onMouseOver={e => e.target.style.transform = 'translateY(-2px)'}
           onMouseOut={e => e.target.style.transform = 'translateY(0)'}>
          Allocate Resources
        </button>
      )}

      {viewType === 'driver' && trip.status === 'allocated' && (
        <button onClick={onStartTrip} style={{
          width: '100%',
          padding: '0.875rem',
          background: 'linear-gradient(135deg, #10b981 0%, #059669 100%)',
          border: 'none',
          borderRadius: '10px',
          color: '#fff',
          fontSize: '0.9rem',
          fontWeight: 700,
          cursor: 'pointer',
          marginTop: '1.25rem',
          transition: 'all 0.3s',
          fontFamily: 'inherit'
        }} onMouseOver={e => e.target.style.transform = 'translateY(-2px)'}
           onMouseOut={e => e.target.style.transform = 'translateY(0)'}>
          Start Trip
        </button>
      )}

      {viewType === 'driver' && trip.status === 'ongoing' && (
        <button onClick={onEndTrip} style={{
          width: '100%',
          padding: '0.875rem',
          background: 'linear-gradient(135deg, #ef4444 0%, #dc2626 100%)',
          border: 'none',
          borderRadius: '10px',
          color: '#fff',
          fontSize: '0.9rem',
          fontWeight: 700,
          cursor: 'pointer',
          marginTop: '1.25rem',
          transition: 'all 0.3s',
          fontFamily: 'inherit'
        }} onMouseOver={e => e.target.style.transform = 'translateY(-2px)'}
           onMouseOut={e => e.target.style.transform = 'translateY(0)'}>
          Complete Trip
        </button>
      )}
    </div>
  );
};

const StatCard = ({ title, value, icon, color }) => (
  <div style={{
    background: 'rgba(24, 24, 24, 0.6)',
    backdropFilter: 'blur(20px)',
    border: '1px solid rgba(255, 255, 255, 0.08)',
    borderRadius: '16px',
    padding: '1.75rem',
    boxShadow: '0 4px 16px rgba(0, 0, 0, 0.3)'
  }}>
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '1rem' }}>
      <div style={{
        width: '48px',
        height: '48px',
        background: `${color}20`,
        border: `1px solid ${color}40`,
        borderRadius: '12px',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        color: color
      }}>
        {React.cloneElement(icon, { size: 24 })}
      </div>
    </div>
    <div style={{ 
      fontSize: '2.5rem', 
      fontWeight: 800, 
      color: '#e8e8e8',
      marginBottom: '0.5rem',
      letterSpacing: '-0.02em'
    }}>
      {value}
    </div>
    <div style={{ 
      fontSize: '0.875rem', 
      color: '#888',
      fontWeight: 600,
      textTransform: 'uppercase',
      letterSpacing: '0.05em'
    }}>
      {title}
    </div>
  </div>
);

const FormInput = ({ label, icon, textarea, ...props }) => (
  <div>
    <label style={{ 
      display: 'block', 
      marginBottom: '0.5rem', 
      color: '#b0b0b0',
      fontSize: '0.875rem',
      fontWeight: 600,
      textTransform: 'uppercase',
      letterSpacing: '0.05em'
    }}>
      {label}
    </label>
    <div style={{ position: 'relative' }}>
      {icon && (
        <div style={{ 
          position: 'absolute', 
          left: '1rem', 
          top: '50%', 
          transform: 'translateY(-50%)',
          color: '#666'
        }}>
          {icon}
        </div>
      )}
      {textarea ? (
        <textarea
          {...props}
          style={{
            width: '100%',
            padding: '1rem',
            background: 'rgba(255, 255, 255, 0.05)',
            border: '1px solid rgba(255, 255, 255, 0.1)',
            borderRadius: '12px',
            color: '#e0e0e0',
            fontSize: '0.95rem',
            fontFamily: 'inherit',
            resize: 'vertical',
            minHeight: '100px'
          }}
        />
      ) : (
        <input
          {...props}
          style={{
            width: '100%',
            padding: '1rem',
            paddingLeft: icon ? '3rem' : '1rem',
            background: 'rgba(255, 255, 255, 0.05)',
            border: '1px solid rgba(255, 255, 255, 0.1)',
            borderRadius: '12px',
            color: '#e0e0e0',
            fontSize: '0.95rem',
            fontFamily: 'inherit'
          }}
        />
      )}
    </div>
  </div>
);

const InfoItem = ({ icon, label, value }) => (
  <div style={{ 
    display: 'flex', 
    alignItems: 'center', 
    gap: '0.75rem',
    padding: '0.75rem',
    background: 'rgba(255, 255, 255, 0.03)',
    borderRadius: '8px'
  }}>
    <div style={{ color: '#666' }}>{icon}</div>
    <div style={{ flex: 1 }}>
      <div style={{ fontSize: '0.75rem', color: '#888', marginBottom: '0.125rem', fontWeight: 600 }}>
        {label}
      </div>
      <div style={{ color: '#e0e0e0', fontSize: '0.9rem', fontWeight: 500 }}>
        {value}
      </div>
    </div>
  </div>
);

const EmptyState = ({ message }) => (
  <div style={{
    background: 'rgba(24, 24, 24, 0.4)',
    border: '1px solid rgba(255, 255, 255, 0.06)',
    borderRadius: '16px',
    padding: '3rem',
    textAlign: 'center',
    color: '#666'
  }}>
    <div style={{ fontSize: '1.125rem', fontWeight: 600 }}>{message}</div>
  </div>
);

export default GovRideApp;
