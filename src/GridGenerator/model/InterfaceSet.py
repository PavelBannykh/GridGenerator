from abc import ABC, abstractmethod
from GridGenerator.model.EnumSet import EqvProviderType, VarProviderType

# Абстрактный класс для предоставления переменных
class IVarProvider(ABC):
    @property
    @abstractmethod
    def obj_var_type(self) -> VarProviderType:
        pass

class IEqvProvider(ABC):
    @property
    @abstractmethod
    def obj_eqv_type(self) -> EqvProviderType:
        pass
