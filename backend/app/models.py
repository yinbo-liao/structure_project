# models.py
from sqlalchemy import (
    Column, Integer, String, DateTime, Text, Boolean, JSON,
    ForeignKey, Float, Table, UniqueConstraint, Index, Enum,
    event
)
from sqlalchemy.ext.declarative import declarative_base, declared_attr
from sqlalchemy.orm import relationship, validates
from sqlalchemy.sql import func
from datetime import datetime
import enum
import hashlib

from .utils import weld_length

Base = declarative_base()

# ============ ENUMERATIONS ============
class UserRole(str, enum.Enum):
    ADMIN = "admin"
    INSPECTOR = "inspector"
    VISITOR = "visitor"

class ProjectType(str, enum.Enum):
    STRUCTURE = "structure"
    PIPE = "pipe"

class InspectionCategory(str, enum.Enum):
    TYPE_I = "type-I"
    TYPE_II = "type-II"
    TYPE_III = "type-III"
    SPECIAL = "Special"

class InspectionStatus(str, enum.Enum):
    PENDING = "pending"
    IN_PROGRESS = "in-progress"
    COMPLETED = "completed"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    RFI_RAISED = "RFI Raised"
    

class NDTTypes(str, enum.Enum):
    MT = "MT"
    PT = "PT"
    RT = "RT"
    UT = "UT"
    PAUT = "PAUT"
    MPI = "MPI"
    FT = "FT"
    PMI = "PMI"

class WeldSite(str, enum.Enum):
    SHOP = "shop"
    FIELD = "field"

# ============ ASSOCIATION TABLES ============
user_projects = Table(
    'user_projects',
    Base.metadata,
    Column('user_id', Integer, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
    Column('project_id', Integer, ForeignKey('projects.id', ondelete='CASCADE'), primary_key=True)
)

# ============ BASE MIXIN CLASSES ============
class TimestampMixin:
    """Mixin for automatic timestamp management"""
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

class AuditMixin:
    """Mixin for audit trail"""
    created_by = Column(Integer, ForeignKey('users.id'), nullable=True)
    updated_by = Column(Integer, ForeignKey('users.id'), nullable=True)
    
    # Relationships for audit trail
    @declared_attr
    def creator(cls):
        return relationship("User", foreign_keys=[cls.created_by])
    
    @declared_attr
    def updater(cls):
        return relationship("User", foreign_keys=[cls.updated_by])

class ProjectRelationMixin:
    """Mixin for project relationships with cascade delete"""
    project_id = Column(Integer, ForeignKey("projects.id", ondelete='CASCADE'), nullable=False, index=True)
    
    @declared_attr
    def project(cls):
        """Relationship to Project - to be set in concrete classes"""
        return relationship("Project", back_populates=None)

# ============ UTILITY FUNCTIONS ============
def create_unique_index_name(table_name: str, *columns: str) -> str:
    """Generate consistent index names"""
    return f"idx_{table_name}_{'_'.join(columns)}"

def create_unique_constraint_name(table_name: str, *columns: str) -> str:
    """Generate consistent constraint names.

    PostgreSQL rejects identifiers longer than 63 characters, so long generated
    names are truncated and suffixed with a stable hash to stay unique.
    """
    name = f"uq_{table_name}_{'_'.join(columns)}"
    if len(name) <= 63:
        return name
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    return f"{name[:54]}_{digest}"

# ============ CORE MODELS ============
class User(Base, TimestampMixin):
    """User accounts for system access"""
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(255))
    role = Column(Enum(UserRole), default=UserRole.INSPECTOR, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    password_change_required = Column(Boolean, default=True, nullable=False)
    last_login = Column(DateTime(timezone=True))
    # Login lockout: after MAX_FAILED_LOGIN_ATTEMPTS wrong passwords the
    # account is suspended until locked_until (one day).
    failed_login_attempts = Column(Integer, default=0, nullable=False, server_default="0")
    locked_until = Column(DateTime(timezone=True))
    # Access tokens embed this value; incrementing it revokes every token
    # issued for the account (logout, password change, forced reset).
    token_version = Column(Integer, default=0, nullable=False, server_default="0")
    
    # Relationships
    assigned_projects = relationship(
        "Project", 
        secondary=user_projects, 
        back_populates="assigned_users",
        lazy="dynamic"
    )
    owned_projects = relationship(
        "Project", 
        back_populates="owner",
        foreign_keys="Project.owner_id",
        lazy="dynamic"
    )
    
    # Audit relationships - Commented out due to SQLAlchemy initialization error
    # created_items = relationship("AuditMixin", foreign_keys="AuditMixin.created_by", viewonly=True)
    # updated_items = relationship("AuditMixin", foreign_keys="AuditMixin.updated_by", viewonly=True)
    
    __table_args__ = (
        Index(create_unique_index_name(__tablename__, 'email'), 'email'),
        Index(create_unique_index_name(__tablename__, 'role'), 'role'),
        Index(create_unique_index_name(__tablename__, 'is_active'), 'is_active'),
    )
    
    @validates('email')
    def validate_email(self, key, email):
        """Email validation"""
        if '@' not in email:
            raise ValueError("Invalid email format")
        return email.lower()


class Project(Base, TimestampMixin):
    """Project container for structure projects"""
    __tablename__ = "projects"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    code = Column(String(50), unique=True, nullable=False)
    description = Column(Text)
    # Project profile shown on the project management screen
    builder_name = Column(String(255), nullable=True)
    # Logos are stored inline as image data URLs so no file storage is required.
    builder_logo = Column(Text, nullable=True)
    client_name = Column(String(255), nullable=True)
    client_logo = Column(Text, nullable=True)
    project_class = Column(String(100), nullable=True)
    # project_type = Column(Enum(ProjectType), default=ProjectType.STRUCTURE, nullable=False)
    # Use String to avoid Enum validation issues between DB and SQLAlchemy
    project_type = Column(String(50), default="structure", nullable=False)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    
    # Relationships
    owner = relationship(
        "User", 
        back_populates="owned_projects", 
        foreign_keys=[owner_id]
    )
    assigned_users = relationship(
        "User", 
        secondary=user_projects, 
        back_populates="assigned_projects",
        lazy="dynamic"
    )
    
    # Will be populated after all models are defined
    __table_args__ = (
        Index(create_unique_index_name(__tablename__, 'code'), 'code'),
        Index(create_unique_index_name(__tablename__, 'project_type'), 'project_type'),
        Index(create_unique_index_name(__tablename__, 'owner_id'), 'owner_id'),
        Index(create_unique_index_name(__tablename__, 'is_active'), 'is_active'),
    )


# ============ ABSTRACT BASE MODELS ============
class MasterJointList(Base, TimestampMixin, ProjectRelationMixin):
    """Abstract base for master joint lists"""
    __abstract__ = True
    
    id = Column(Integer, primary_key=True, index=True)
    joint_no = Column(String(50), nullable=False)
    weld_type = Column(String(50))
    weld_length = Column(Float)
    fit_up_report_no = Column(String(50))
    fitup_status = Column(String(20))
    final_report_no = Column(String(50))
    final_status = Column(String(20))
    inspection_category = Column(String(20))
    part1_piece_mark_no = Column(String(100))
    part2_piece_mark_no = Column(String(100))
    
    # Common indexes for abstract class
    __table_args__ = (
        Index(create_unique_index_name('abstract_master_joint', 'project_id'), 'project_id'),
        Index(create_unique_index_name('abstract_master_joint', 'inspection_category'), 'inspection_category'),
        Index(create_unique_index_name('abstract_master_joint', 'fitup_status'), 'fitup_status'),
        Index(create_unique_index_name('abstract_master_joint', 'final_status'), 'final_status'),
    )


class MaterialRegister(Base, TimestampMixin, ProjectRelationMixin):
    """Abstract base for material registers"""
    __abstract__ = True
    
    id = Column(Integer, primary_key=True, index=True)
    piece_mark_no = Column(String(100), nullable=False)
    material_type = Column(String(50))
    grade = Column(String(50))
    thickness = Column(String(20))
    heat_no = Column(String(50))
    material_report_no = Column(String(50))
    inspection_status = Column(String(20))
    
    __table_args__ = (
        Index(create_unique_index_name('abstract_material', 'project_id'), 'project_id'),
        Index(create_unique_index_name('abstract_material', 'piece_mark_no'), 'piece_mark_no'),
        Index(create_unique_index_name('abstract_material', 'inspection_status'), 'inspection_status'),
    )


class FitUpInspection(Base, TimestampMixin, ProjectRelationMixin):
    """Abstract base for fit-up inspections"""
    __abstract__ = True
    
    id = Column(Integer, primary_key=True, index=True)
    joint_no = Column(String(50))
    weld_type = Column(String(50))
    weld_site = Column(String(20))
    weld_length = Column(Float)
    fit_up_date = Column(DateTime(timezone=True))
    fit_up_report_no = Column(String(50))
    fit_up_result = Column(String(20))
    remarks = Column(Text)
    updated_by = Column(String(100))
    inspection_category = Column(String(20))
    
    # Material details
    part1_piece_mark_no = Column(String(100))
    part2_piece_mark_no = Column(String(100))
    part1_material_type = Column(String(50))
    part1_grade = Column(String(50))
    part1_thickness = Column(String(20))
    part1_heat_no = Column(String(50))
    part2_material_type = Column(String(50))
    part2_grade = Column(String(50))
    part2_thickness = Column(String(20))
    part2_heat_no = Column(String(50))
    
    # Foreign key will be defined in concrete classes
    master_joint_id = Column(Integer, nullable=True)


class FinalInspection(Base, TimestampMixin, ProjectRelationMixin):
    """Abstract base for final inspections"""
    __abstract__ = True
    
    id = Column(Integer, primary_key=True, index=True)
    joint_no = Column(String(50))
    weld_type = Column(String(50))
    weld_site = Column(String(20))
    weld_length = Column(Float)
    final_date = Column(DateTime(timezone=True))
    final_report_no = Column(String(50))
    final_result = Column(String(20))
    ndt_type = Column(String(20))
    remarks = Column(Text)
    inspection_category = Column(String(20))
    
    # Welder details
    wps_no = Column(String(50))
    welder_no = Column(String(50))
    welder_validity = Column(String(20))
    
    # Foreign key will be defined in concrete classes
    fitup_id = Column(Integer, nullable=True)


class NDTRequest(Base, TimestampMixin, ProjectRelationMixin):
    """Abstract base for NDT requests"""
    __abstract__ = True
    
    id = Column(Integer, primary_key=True, index=True)
    project_name = Column(String(100))
    project_code = Column(String(20))
    department = Column(String(20))
    incharge_person = Column(String(100))
    contact = Column(String(50))
    request_time = Column(DateTime(timezone=True))
    contractor = Column(String(20))
    job_code = Column(String(50))
    job_location = Column(String(100))
    test_time = Column(DateTime(timezone=True))
    requirement = Column(Text)
    detail_description = Column(Text)
    status = Column(String(20))
    ndt_type = Column(Enum(NDTTypes))
    weld_length = Column(Float)
    ndt_report_no = Column(String(100))
    ndt_result = Column(String(20))
    inspection_category = Column(String(20))
    
    # Weld details
    weld_type = Column(String(50))
    weld_size = Column(Float)
    weld_process = Column(String(50))
    joint_no = Column(String(50))
    welder_no = Column(String(50))
    
    # Foreign key will be defined in concrete classes
    final_id = Column(Integer, nullable=False)


class NDTStatusRecord(Base, TimestampMixin, ProjectRelationMixin):
    """Abstract base for NDT status records"""
    __abstract__ = True
    
    id = Column(Integer, primary_key=True, index=True)
    weld_type = Column(String(50))
    welder_no = Column(String(50))
    test_length = Column(Float)
    weld_site = Column(String(20))
    ndt_type = Column(Enum(NDTTypes))
    joint_no = Column(String(50))
    ndt_report_no = Column(String(100))
    weld_length = Column(Float)
    ndt_result = Column(String(20))
    rejected_length = Column(Float, default=0.0)
    inspection_category = Column(String(20))
    
    # Foreign key will be defined in concrete classes
    final_id = Column(Integer, nullable=False)





# ============ PROJECT MODELS ============
class StructureMasterJointList(MasterJointList):
    __tablename__ = "structure_master_joint_list"
    
    # Structure-specific fields
    block_no = Column(String(50))
    draw_no = Column(String(50), nullable=False)
    structure_category = Column(String(50), nullable=False)
    page_no = Column(String(50), nullable=False)
    drawing_rev = Column(String(20), nullable=False)
    thickness = Column(String(20))
    
    # NDT Testing Columns for each method
    ndt_rt_report_no = Column(String(100))
    ndt_rt_result = Column(String(20))
    ndt_ut_report_no = Column(String(100))
    ndt_ut_result = Column(String(20))
    ndt_mpi_report_no = Column(String(100))
    ndt_mpi_result = Column(String(20))
    ndt_pt_report_no = Column(String(100))
    ndt_pt_result = Column(String(20))
    ndt_pmi_report_no = Column(String(100))
    ndt_pmi_result = Column(String(20))
    ndt_ft_report_no = Column(String(100))
    ndt_ft_result = Column(String(20))
    ndt_paut_report_no = Column(String(100))
    ndt_paut_result = Column(String(20))
    
    # Comprehensive NDT Status
    ndt_comprehensive_status = Column(String(50))
    ndt_last_sync = Column(DateTime(timezone=True))
    ndt_sync_status = Column(String(20))
    
    __table_args__ = (
        UniqueConstraint(
            'project_id', 'draw_no', 'structure_category', 'page_no', 'drawing_rev', 'joint_no',
            name=create_unique_constraint_name(__tablename__, 'project', 'draw', 'category', 'page', 'rev', 'joint')
        ),
        Index(create_unique_index_name(__tablename__, 'block_no'), 'block_no'),
        Index(create_unique_index_name(__tablename__, 'draw_no', 'page_no'), 'draw_no', 'page_no'),
        Index(create_unique_index_name(__tablename__, 'structure_category'), 'structure_category'),
        Index(create_unique_index_name(__tablename__, 'ndt_comprehensive_status'), 'ndt_comprehensive_status'),
        Index(create_unique_index_name(__tablename__, 'ndt_last_sync'), 'ndt_last_sync'),
        Index(create_unique_index_name(__tablename__, 'ndt_sync_status'), 'ndt_sync_status'),
        Index('idx_master_joint_category', 'inspection_category'),
        Index('idx_structure_master_joint_project_draw', 'project_id', 'draw_no'),
        Index('idx_structure_master_joint_project_id_id', 'project_id', 'id'),
    )


class StructureMaterialRegister(MaterialRegister):
    __tablename__ = "structure_material_register"
    
    # Structure-specific fields
    block_no = Column(String(50))
    structure_spec = Column(String(50))
    structure_category = Column(String(50))
    drawing_no = Column(String(50))
    drawing_rev = Column(String(20))
    width = Column(String(20))
    length = Column(String(20))
    
    __table_args__ = (
        UniqueConstraint(
            'project_id', 'piece_mark_no',
            name=create_unique_constraint_name(__tablename__, 'project', 'piece_mark')
        ),
        Index(create_unique_index_name(__tablename__, 'block_no'), 'block_no'),
        Index(create_unique_index_name(__tablename__, 'structure_category'), 'structure_category'),
        Index('idx_structure_material_project_id_id', 'project_id', 'id'),
    )


class StructureFitUpInspection(FitUpInspection):
    __tablename__ = "structure_fitup_inspection"
    
    # Structure-specific fields
    block_no = Column(String(50))
    draw_no = Column(String(50))
    structure_category = Column(String(50))
    page_no = Column(String(50))
    drawing_rev = Column(String(20))
    
    # Foreign keys
    master_joint_id = Column(Integer, ForeignKey("structure_master_joint_list.id", ondelete='SET NULL'))
    
    # Relationships
    master_joint = relationship(
        "StructureMasterJointList", 
        backref="structure_fitup_records",
        foreign_keys=[master_joint_id]
    )
    
    __table_args__ = (
        Index(create_unique_index_name(__tablename__, 'master_joint'), 'master_joint_id'),
        Index(create_unique_index_name(__tablename__, 'block_no'), 'block_no'),
        Index(create_unique_index_name(__tablename__, 'draw_no', 'page_no'), 'draw_no', 'page_no'),
        Index('idx_structure_fitup_project_id_id', 'project_id', 'id'),
    )


class StructureFinalInspection(FinalInspection):
    __tablename__ = "structure_final_inspection"
    
    # Structure-specific fields
    block_no = Column(String(50))
    draw_no = Column(String(50))
    structure_category = Column(String(50))
    page_no = Column(String(50))
    
    # Foreign keys
    fitup_id = Column(Integer, ForeignKey("structure_fitup_inspection.id", ondelete='CASCADE'))
    
    # Relationships
    fitup = relationship(
        "StructureFitUpInspection", 
        backref="structure_final",
        foreign_keys=[fitup_id],
        uselist=False
    )
    
    __table_args__ = (
        Index(create_unique_index_name(__tablename__, 'fitup'), 'fitup_id'),
        Index(create_unique_index_name(__tablename__, 'block_no'), 'block_no'),
        Index(create_unique_index_name(__tablename__, 'structure_category'), 'structure_category'),
        Index('idx_final_date', 'final_date'),
        Index('idx_structure_final_project_date', 'project_id', 'final_date'),
        Index('idx_structure_final_result', 'final_result'),
        Index('idx_structure_final_project_id_id', 'project_id', 'id'),
    )


class StructureNDTRequest(NDTRequest):
    __tablename__ = "structure_ndt_requests"
    
    # Structure-specific fields
    draw_no = Column(String(50))
    structure_category = Column(String(50))
    page_no = Column(String(50))
    drawing_rev = Column(String(20))
    block_no = Column(String(50))
    thickness = Column(String(20))
    
    # Foreign keys
    final_id = Column(Integer, ForeignKey("structure_final_inspection.id", ondelete='CASCADE'))
    
    # Relationships
    final = relationship("StructureFinalInspection", foreign_keys=[final_id])
    
    __table_args__ = (
        UniqueConstraint(
            'project_id', 'draw_no', 'structure_category', 'page_no', 'drawing_rev', 'joint_no', 'ndt_type',
            name=create_unique_constraint_name(__tablename__, 'project', 'draw', 'category', 'page', 'rev', 'joint', 'method')
        ),
        Index(create_unique_index_name(__tablename__, 'final'), 'final_id'),
        Index(create_unique_index_name(__tablename__, 'draw_no', 'page_no', 'joint_no'), 
              'draw_no', 'page_no', 'joint_no'),
        Index(create_unique_index_name(__tablename__, 'block_no'), 'block_no'),
        Index('idx_structure_ndt_request_project_id_id', 'project_id', 'id'),
    )


class StructureNDTStatusRecord(NDTStatusRecord):
    __tablename__ = "structure_ndt_status_records"
    
    # Structure-specific fields
    draw_no = Column(String(50))
    structure_category = Column(String(50))
    page_no = Column(String(50))
    drawing_rev = Column(String(20))
    block_no = Column(String(50))
    thickness = Column(String(20))
    
    # Override ndt_type to use String instead of Enum to handle comma-separated values
    ndt_type = Column(String(20))
    
    # Foreign keys
    final_id = Column(Integer, ForeignKey("structure_final_inspection.id", ondelete='CASCADE'))
    
    # Relationships
    final = relationship("StructureFinalInspection", foreign_keys=[final_id])
    
    __table_args__ = (
        Index(create_unique_index_name(__tablename__, 'final'), 'final_id'),
        Index(create_unique_index_name(__tablename__, 'block_no'), 'block_no'),
        Index(create_unique_index_name(__tablename__, 'ndt_type'), 'ndt_type'),
        Index(create_unique_index_name(__tablename__, 'draw_no', 'page_no'), 'draw_no', 'page_no'),
        Index('idx_structure_ndt_status_project_method', 'project_id', 'ndt_type'),
        Index('idx_structure_ndt_status_project_id_id', 'project_id', 'id'),
    )


# ============ ADDITIONAL MODELS ============
class WPSRegister(Base, TimestampMixin, ProjectRelationMixin):
    """Welding Procedure Specification Register"""
    __tablename__ = "wps_register"

    id = Column(Integer, primary_key=True, index=True)
    wps_no = Column(String(50), nullable=False)
    job_trade = Column(String(20))
    position = Column(String(20))
    process = Column(String(50))
    material_group = Column(String(50))
    thickness_range = Column(String(50))
    # pipe_dia column removed as per structure project requirements
    status = Column(String(20), default="active")
    
    __table_args__ = (
        UniqueConstraint(
            'project_id', 'wps_no',
            name=create_unique_constraint_name(__tablename__, 'project', 'wps_no')
        ),
        Index(create_unique_index_name(__tablename__, 'wps_no'), 'wps_no'),
        Index(create_unique_index_name(__tablename__, 'status'), 'status'),
        Index('idx_wps_register_project_id_id', 'project_id', 'id'),
    )


class WelderRegister(Base, TimestampMixin, ProjectRelationMixin):
    """Welder Qualification Register"""
    __tablename__ = "welder_register"

    id = Column(Integer, primary_key=True, index=True)
    welder_no = Column(String(50), nullable=False)
    welder_name = Column(String(100))
    qualification = Column(String(100))
    qualified_material = Column(String(50))
    thickness_range = Column(String(50))
    weld_process = Column(String(50))
    qualified_position = Column(String(20))
    validity = Column(String(100))
    status = Column(String(20), default="active")
    
    __table_args__ = (
        UniqueConstraint(
            'project_id', 'welder_no', 'weld_process', 'qualified_position',
            name=create_unique_constraint_name(__tablename__, 'project', 'welder_no', 'weld_process', 'qualified_position')
        ),
        Index(create_unique_index_name(__tablename__, 'welder_no'), 'welder_no'),
        Index(create_unique_index_name(__tablename__, 'status'), 'status'),
        Index(create_unique_index_name(__tablename__, 'validity'), 'validity'),
        Index('idx_welder_register_project_id_id', 'project_id', 'id'),
    )


class NDTRequirement(Base, TimestampMixin, ProjectRelationMixin):
    """NDT Requirements per Project"""
    __tablename__ = "ndt_requirements"

    id = Column(Integer, primary_key=True, index=True)
    method = Column(Enum(NDTTypes), nullable=False)
    required = Column(Boolean, default=True, nullable=False)
    
    __table_args__ = (
        UniqueConstraint(
            'project_id', 'method',
            name=create_unique_constraint_name(__tablename__, 'project', 'method')
        ),
        Index(create_unique_index_name(__tablename__, 'method'), 'method'),
        Index(create_unique_index_name(__tablename__, 'required'), 'required'),
    )


class NDTTest(Base, TimestampMixin, ProjectRelationMixin):
    """NDT Test Results"""
    __tablename__ = "ndt_tests"

    id = Column(Integer, primary_key=True, index=True)
    final_id = Column(Integer, nullable=False)  # Can be pipe or structure final ID
    # project_type = Column(Enum(ProjectType), nullable=False)
    # Use String to avoid Enum validation issues
    project_type = Column(String(50), nullable=False)
    method = Column(Enum(NDTTypes), nullable=False)
    result = Column(String(20))
    report_no = Column(String(100))
    tested_by = Column(String(100))
    test_date = Column(DateTime(timezone=True))
    test_length = Column(Float)
    weld_length = Column(Float)
    remarks = Column(Text)
    
    __table_args__ = (
        Index(create_unique_index_name(__tablename__, 'final_id'), 'final_id'),
        Index(create_unique_index_name(__tablename__, 'project_type'), 'project_type'),
        Index(create_unique_index_name(__tablename__, 'method'), 'method'),
        Index(create_unique_index_name(__tablename__, 'test_date'), 'test_date'),
        Index(create_unique_index_name(__tablename__, 'result'), 'result'),
        Index('idx_ndt_tests_project_id_id', 'project_id', 'id'),
    )


# ============ AI ASSISTANT MODELS ============
class AIConversation(Base, TimestampMixin):
    """A user's assistant conversation scoped to one project."""
    __tablename__ = "ai_conversations"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    title = Column(String(200))
    summary = Column(Text)
    summary_updated_at = Column(DateTime(timezone=True))
    summarized_through_id = Column(Integer, default=0, nullable=False)

    messages = relationship(
        "AIMessage",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="AIMessage.id",
    )

    __table_args__ = (
        Index("idx_ai_conversations_user_project_updated", "user_id", "project_id", "updated_at"),
        Index("idx_ai_conversations_project_updated", "project_id", "updated_at"),
    )


class AIMessage(Base, TimestampMixin):
    """One persisted turn (user, assistant, or tool result) in a conversation."""
    __tablename__ = "ai_messages"

    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(
        Integer,
        ForeignKey("ai_conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role = Column(String(16), nullable=False)
    content = Column(Text, nullable=False)
    citations = Column(JSON)
    findings = Column(JSON)
    tool_runs = Column(JSON)
    tokens = Column(Integer, default=0, nullable=False)

    conversation = relationship("AIConversation", back_populates="messages")

    __table_args__ = (
        Index("idx_ai_messages_conversation_created", "conversation_id", "created_at"),
    )


class IdempotencyRecord(Base, TimestampMixin):
    """Durable replay record for retryable write endpoints.

    Uniqueness is scoped to (user, method, path, Idempotency-Key); completed
    responses are replayed while the reservation row is in-flight
    (status_code=0) or belongs to a different request payload.
    """
    __tablename__ = "idempotency_records"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    idempotency_key = Column(String(128), nullable=False)
    method = Column(String(10), nullable=False)
    path = Column(String(255), nullable=False)
    request_hash = Column(String(64), nullable=False)
    status_code = Column(Integer, nullable=False, default=0)
    response_body = Column(Text, nullable=False, default="")
    expires_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "user_id", "method", "path", "idempotency_key",
            name="uq_idempotency_user_route_key",
        ),
        Index("ix_idempotency_records_expires_at", "expires_at"),
    )


class AuditLog(Base):
    """Durable, tamper-evident audit trail (SEC-006).

    ``details`` contains sanitized before/after snapshots; ``prev_hash`` and
    ``entry_hash`` form a SHA-256 chain over the previous entry hash plus the
    canonical audit fields, so any edit to an earlier row invalidates every
    subsequent hash.
    """
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    actor = Column(String(255), nullable=True, index=True)
    action = Column(String(64), nullable=False, index=True)
    entity = Column(String(64), nullable=False, index=True)
    record_id = Column(Integer, nullable=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    details = Column(JSON, nullable=True)
    prev_hash = Column(String(64), nullable=True)
    entry_hash = Column(String(64), nullable=False, index=True)

    __table_args__ = (
        Index("ix_audit_logs_entity_id", "entity", "id"),
    )


class BackgroundJob(Base, TimestampMixin):
    """Durable background job record for REL-001 opt-in async work."""
    __tablename__ = "background_jobs"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind = Column(String(64), nullable=False, index=True)
    status = Column(String(20), nullable=False, default="queued", index=True)
    progress = Column(Integer, nullable=False, default=0)
    payload = Column(JSON, nullable=True)
    result = Column(JSON, nullable=True)
    error_message = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_background_jobs_project_status", "project_id", "status"),
    )


# ============ POST-DEFINITION RELATIONSHIPS ============
# Define relationships after all classes are defined to avoid circular references

# Project relationships

Project.structure_master_joints = relationship(
    "StructureMasterJointList", 
    backref="project_ref",
    cascade="all, delete-orphan",
    lazy="dynamic"
)

Project.structure_material_registers = relationship(
    "StructureMaterialRegister", 
    backref="project_ref",
    cascade="all, delete-orphan",
    lazy="dynamic"
)

Project.structure_fitup_inspections = relationship(
    "StructureFitUpInspection", 
    backref="project_ref",
    cascade="all, delete-orphan",
    lazy="dynamic"
)

Project.structure_final_inspections = relationship(
    "StructureFinalInspection", 
    backref="project_ref",
    cascade="all, delete-orphan",
    lazy="dynamic"
)

Project.structure_ndt_requests = relationship(
    "StructureNDTRequest", 
    backref="project_ref",
    cascade="all, delete-orphan",
    lazy="dynamic"
)

Project.structure_ndt_status_records = relationship(
    "StructureNDTStatusRecord", 
    backref="project_ref",
    cascade="all, delete-orphan",
    lazy="dynamic"
)
Project.wps_registers = relationship(
    "WPSRegister",
    backref="project_ref",
    cascade="all, delete-orphan",
    lazy="dynamic"
)
Project.welder_registers = relationship(
    "WelderRegister",
    backref="project_ref",
    cascade="all, delete-orphan",
    lazy="dynamic"
)
Project.ndt_requirements = relationship(
    "NDTRequirement",
    backref="project_ref",
    cascade="all, delete-orphan",
    lazy="dynamic"
)
Project.ndt_tests = relationship(
    "NDTTest",
    backref="project_ref",
    cascade="all, delete-orphan",
    lazy="dynamic"
)

# Update abstract mixins with correct relationships
# Map table names to their corresponding relationship names in Project class
table_to_relationship_map = {

    'structure_master_joint_list': 'structure_master_joints',
    
    'structure_material_register': 'structure_material_registers',

    'structure_fitup_inspection': 'structure_fitup_inspections',
  
    'structure_final_inspection': 'structure_final_inspections',

    'structure_ndt_requests': 'structure_ndt_requests',

    'structure_ndt_status_records': 'structure_ndt_status_records',
    
    'wps_register': 'wps_registers',
    'welder_register': 'welder_registers',
}

for cls in [ StructureMasterJointList,
            StructureMaterialRegister,
             StructureFitUpInspection,
            StructureFinalInspection,
            StructureNDTRequest,
             StructureNDTStatusRecord,
             WPSRegister,
             WelderRegister,
             NDTRequirement,
             NDTTest]:
    rel_name = table_to_relationship_map.get(cls.__tablename__, cls.__tablename__)
    cls.project = relationship("Project", back_populates=rel_name, overlaps="project_ref")


# ============ EVENT LISTENERS ============
@event.listens_for(StructureFitUpInspection, 'before_insert')
@event.listens_for(StructureFitUpInspection, 'before_update')
def populate_structure_fitup_material_details(mapper, connection, target):
    """Populate material details from material register for structure fit-up"""
    from sqlalchemy.orm import Session
    
    # Create a session from the connection
    session = Session(bind=connection)
    
    # Populate part1 material details
    if target.part1_piece_mark_no and target.project_id:
        pm1 = target.part1_piece_mark_no.strip()
        material = session.query(StructureMaterialRegister).filter(
            StructureMaterialRegister.project_id == target.project_id,
            StructureMaterialRegister.piece_mark_no == pm1
        ).first()
        
        if material:
            target.part1_material_type = material.material_type
            target.part1_grade = material.grade
            target.part1_thickness = material.thickness
            target.part1_heat_no = material.heat_no
    
    # Populate part2 material details
    if target.part2_piece_mark_no and target.project_id:
        pm2 = target.part2_piece_mark_no.strip()
        material = session.query(StructureMaterialRegister).filter(
            StructureMaterialRegister.project_id == target.project_id,
            StructureMaterialRegister.piece_mark_no == pm2
        ).first()
        
        if material:
            target.part2_material_type = material.material_type
            target.part2_grade = material.grade
            target.part2_thickness = material.thickness
            target.part2_heat_no = material.heat_no

# ============ HELPER FUNCTIONS ============
def get_model_for_project_type(project_type: ProjectType, model_name: str):
    """Get the appropriate model class based on project type"""
    model_map = {
        ProjectType.STRUCTURE: {
            'master_joint': StructureMasterJointList,
            'material_register': StructureMaterialRegister,
            'fitup_inspection': StructureFitUpInspection,
            'final_inspection': StructureFinalInspection,
            'ndt_request': StructureNDTRequest,
            'ndt_status': StructureNDTStatusRecord,
        }
    }
    return model_map.get(project_type, {}).get(model_name)
